# Testing

What is run, when, and what each thing is for. Everything that tests the program is in this folder:

| | |
|---|---|
| `automated/` | The automated tests, one file per area, run by `./geneseeer test` |
| `walk.py`, `visitor.py` | A walk through a running copy, page by page, as a scripted visitor: the build ends with it |
| `browser.py` | A real browser driven from a script (a Chromium, or a Firefox), which the checks below look through |
| `crawl.py` | Every page a login reaches from the bar and the panel, at five widths, as any login |
| `behavior.py` | The pieces of the interface, used: lists sorted and narrowed, menus, the dialog, typing and saving, leaving with something unsaved, a badge and a photo changed where they are shown, and the main pages left alone to see that they are still |
| `maptools.py` | The map, worked: every tool pressed and every form of its panel used, with a pointer, keys and a finger |
| `accounts.py` | Email logins, used: an account set up on the login page (nothing People has shown on the way; approved by an admin where new accounts wait for approval), the bar it is given (and the Edit switch as Downloads' collections change), Add files with Edit off, its profile changed and saved, and its password reset by an admin |
| `smoothness.py` | How smoothly the interface moves: what jumps, flickers, stalls or scrolls by itself as every page comes in and as the stack, Edit, Help, sorting, searching, a phone's sheets and the map are used |
| `speed.py` | How fast the interface is: what each page costs the server, the wire and the browser, at a desk's width and a phone's, on this processor and on a slowed one; and how that stands beside an earlier run |
| `update.py` | An update done through the Server page |
| `github_like.py` | GitHub's releases, stood in for on this machine: an update over https with GitHub's redirects and a certificate checked, and each thing that can go wrong on the way |
| `service.py` | The systemd service, tried without installing it |
| `distros.py`, `distros.sh` | A release installed, run as a service and updated on a dozen Linux distributions, each in a throwaway virtual machine |

The automated tests say whether each part does what it should; the rest of this page is what they cannot
see: how a page looks, what the finished binary does, and what happens when one version replaces another.

## Every change

    ./geneseeer test                    # the automated tests: one file per area, in testing/automated/
    ./geneseeer test update             # or one file of them (test_update.py), or one class: update.PageTests

They run from the source, each on an empty data folder of its own, and take a few minutes. Nothing
they need is kept in the source: what they test with (pictures, a certificate and its key) they make. A new
behavior gets a test where the others for its area are; a test that guards something should fail if the
guard is taken out, which is worth trying once when the test is written.

Most of them post names written in the test. `automated/test_forms.py` does not: it reads each page that is
edited as a browser would (`automated/forms.py` works out from a page's HTML what its Save sends, as `ui.js`
does) and saves it with the names the template gave its boxes. A page saved as it was drawn must change
nothing; each box changed by itself must change something that is kept, or be refused with a reason (a box
whose name the server no longer reads fails there, and nowhere else); and a list must send only what was
changed in it. A new page that is edited is added to its list of pages.

One file of them, `automated/test_design.py`, tests no behavior at all: it holds the interface to its design
core (`inventory/static/ui/`). It fails on a color, a length or a duration written in a stylesheet other than
`tokens.css` and `dark.css` (in a script: on a color, or a movement's length), on a `style` attribute or a class that the
core does not know, on a token nobody uses, and on a
tint that could not be read on what it is written on (it mixes the colors again, as a browser does, for a
spread of main and highlight colors). It also fails on a rule a browser would have to try on every element of
a page (one whose selector ends in a list, in `*` or in a bare state), and on a `:has()` asked of what holds
a whole list: both were measured making pages slow to draw. A new piece of interface goes into the core, and
`/design/` shows it.

The code is also read by a linter, for names that are not defined and imports that are not used:

    ruff check --no-cache --select F,E9,PLE --exclude inventory/migrations inventory config deploy testing

(`ruff` is not one of the program's libraries; install it wherever suits.)

## Every build

`deploy/build.sh` does not call anything built until it has

1. run the automated tests again, with the Python and the libraries that go into the binary;
2. started the finished binary on an empty data folder and walked through it (`testing/walk.py`): the setup
   link (and a file that is no backup, refused there), its pages, each kind of change on the map, the lists'
   exports, pictures and files uploaded, looked at and downloaded, map and catalog files, a backup taken,
   downloaded, uploaded and restored, and a release signed with a key that is not the publisher's, which the binary must
   refuse (what it leaves to the checks in a browser, the top of `walk.py` says);
3. found the error log of that walk empty.

`testing/walk.py` can be pointed at any scratch copy by hand: its first lines say how. It changes and deletes
things, so never at an installation in use.

## Before a release

These are done by hand, with the scripts in this folder doing the looking. They need a Chromium or Chrome
started so that it can be driven (the top of `browser.py` has the line), and nothing else. With
`GENESEEER_BROWSER=firefox` set, the same scripts drive a Firefox instead (started as `browser.py` says): the
crawl and the checks after it are worth one run there too, since a second browser reads the same stylesheets and
scripts its own way. `GENESEEER_BROWSER_PORT` points them at a browser listening on a port other than its usual one.

**1. Every page, in a real browser.** Against a copy with real-sized data in it:

    python3 testing/crawl.py http://localhost:8000 NAME --shots /tmp/pages

once as an admin, once as a view-only login (and as a login of each role worth seeing: one without the map,
one that edits but is no admin) and once as `guest`. It opens every page that login can, at five
widths (1500, 1280, 1100, 760 and 390 pixels), with Edit on and off, and reports script errors, pages that scroll
sideways, lists cut off at their edge, tables whose headings have come off their columns, something reaching
out of the panel, one id given to two things, a box or a button with no name for a screen reader to say, a bar
across the top whose pieces run into one another (or Undo and Save cut off), what the search lists reaching out
of the window (it types into the search once at each width) and, at a phone's width, a box whose writing a
phone would zoom in on. (The map is looked at as it opens, and again on a building with several floors.) It changes nothing. Look through the
pictures it saves: nothing else notices a page that is merely ugly. (After a change to the stylesheets that
is meant to change nothing, such as rules taken out, the pictures are also the proof: taken before and after
from two copies of the same data, they should be the same pictures.)

Then, as an admin, against a copy for trying things:

    python3 testing/behavior.py http://localhost:8000 NAME
    python3 testing/maptools.py http://localhost:8000 NAME
    python3 testing/accounts.py http://localhost:8000 ADDRESS NAME

(accounts.py needs email logins on, and someone in People whose login has no password yet, nor permissions of its
own or a building's files to manage, which keep it from being set up there: ADDRESS. It sets up
their account, then resets its password as NAME, so the copy is left as it was but for their phone number and
photo. Run it once with New accounts wait for approval off and once with it on: then the account waits, and it
approves it as NAME.)

The first presses what the crawl only looks at on the pages: a heading sorts, a choice in the panel narrows
the list and says so aloud, a menu opens and closes, the dialog asks with the safe button under the
keyboard, typing wakes Save and Undo, Save and Ctrl+S save, leaving with something unsaved asks (and each of
its three answers does what it says), Esc closes one thing, a row marked for deletion is asked about, a row
of a list opens what is under it, a list sorted on the page leaves nothing to save, a picker opened from a
menu leaves the menu open, a device type's badge opens its color and its icons, a person's photo shows the
one chosen, a model's links end in an empty line, and Edit turned on moves no row and no column of a list, nor the row
being read far down a long one. Last, it leaves the main pages (the map, Inventory, People and
three of Settings) alone for a second each, viewing and editing, and asks the browser how much it did: a page
that keeps drawing itself when nothing is happening (a movement that never ends) is caught there and nowhere
else. It types into one person's role, saves it and puts it back; where it presses Add, what would be sent is
caught on its way and looked at instead.

The second works the map: a room and a device picked with the pointer (each come in on when clicked from afar, as
from the panel; a double-click taken as one click; from close by, the map left where it stands), the floor's lists
of its rooms and devices by type, a cable under it, the wheel, the panel's
edge dragged, keyed and put back (the map holding still under it), each switch of the Layers box, measuring, printing, another building and floor (a building's
floors from their row in its heading, by pointer and keyboard, the stack standing as it stood; a room opened there with less movement asked for; a building opening on the floor last looked at there; a
device found on another floor), the search with the keyboard, and then,
with Edit on, a device, a wall jack and a room placed and deleted again (the device's type chosen at its mark), the room moved, reshaped, turned and
slid by a wall where it stands, a second room drawn corner by corner against it (a corner more and a corner
fewer, the wall they share with its neighbor and, Alt held, without, Esc half way through a drag, the first
press with the outdoor areas switched off), every form of the panel typed into and let go of, a cable's
route drawn and taken back, a camera aimed by its handle, and on a phone's screen the sheet (drawn up and down by
its grip and its heading, folded, opened, kept), the edit tools on one line, a marker tapped,
a marker and a wall dragged with a finger, and a second finger put down on a room being dragged. What it
makes it deletes (the rooms it draws, whatever goes wrong on the way); the top of each script says what the
copy needs to have in it.

Then how smoothly it all moves, as an admin, against a copy with real-sized data (it changes nothing):

    python3 testing/smoothness.py http://localhost:8000 NAME [--port 9333]

It loads every page and presses what moves (the panel's stack on each page, a long level folded and unfolded,
Downloads' collections, a folder opened from its list and a tag at the fronts of Users and Buildings, Edit and Help on every page, a heading that sorts, a find box and the bar's search typed
into, a phone's sheets, and on the map a device, a floor (pressed, and from the keyboard), a building, a device on
another floor found by the search, the wheel, a drag, the panel's edge dragged on the largest floor, Edit, and the
phone's sheet dragged, its grip pressed and another floor tapped),
and asks Chromium what it saw: what moved without being moved (layout shifts), frames that took over 50 ms (with the
script they were in, as file:line), anything that showed and went again or changed size twice in the second after
a press, and the window or the panel scrolled by itself. Its top says the limits. A line that says WRONG names what
moved or stalled; the worst are listed again at the end. Chromium only; the numbers are this machine's, so compare
a change with the run before it on the same machine.

And how fast it is, as an admin, against the same copy (it changes nothing either):

    python3 testing/speed.py http://localhost:8000 NAME [--port 9333] [--slow 4] [--json FILE] [--against FILE] [PATH ...]

For every page: how long the server takes and how much it sends; when the page is painted and when it is all there,
at a desk's width and a phone's, with the browser's cache as a visit leaves it; what a first visit brings over the
wire; and, with `--slow 4`, the same on a processor slowed fourfold (about a cheap Chromebook). Give it the busiest
floor too (`/?floor=N`). `--json FILE` keeps a run, and `--against FILE` sets this run beside a kept one, page by
page, naming what became slower by more than a fifth and 20 ms: keep the run of each release (measured on the same
machine, the same day as the one it is set beside) and compare the next with it. Chromium only.

**2. The update, with real binaries.** The new version must be reachable from the one before it, and that is
only known by doing it. With the previous release's binary in two scratch folders, each with an empty
`geneseeer-data` whose `hosting.json` sets a port of its own, `"listen": "local"` and an `"update_source"` on this
machine (the folder above the repository, or the stand-in's address below; a new copy's own is GitHub's, which a
rehearsal never asks):

- start one in a terminal (`./geneseeer serve`) and the other in the background, and create an admin in each
  with its setup link;
- release the new build (`python3 deploy/release.py "What is new"`);
- update the first through its Server page:

      python3 testing/update.py http://localhost:8797 NAME --address /path/to/the/folder/above/the/repository

  It should come back by itself within a few seconds, on the new version, saying "Updated to version ...";
- update the second with the command: `./geneseeer update --check`, then `./geneseeer update`;
- in each folder afterward: `./geneseeer status` shows the new version running, `geneseeer.previous` is the
  old binary, the Activity page has the update's lines, and `errors.log` is empty.

Do the two over https, as installations update from GitHub, with the releases served by a stand-in for it:

    python3 testing/github_like.py /path/to/the/folder/above/the/repository --certificates /tmp/github_like

Start each copy with `SSL_CERT_FILE=/tmp/github_like/authority.pem` before the command, so that it trusts the
stand-in's certificates for that run, and give it the update address
`https://127.0.0.1:8443/owner/geneseeer` (update.py's `--address` does it on the page). The stand-in prints each
request as it answers it: two redirects, then the file, for latest.json, its signature and the program.

When the pages themselves have changed, do one of the two with real-sized data in it, and before updating
leave a page or two of the old version open with something typed and not saved (a list, the map): saved
after the update, they are the one place where the old pages meet the new server. Then run the crawl and the
checks of step 1 against the updated copy: it is the binary people will have, started the way theirs is.
An installation with data of its own is rehearsed first on a copy of its data folder, in a folder of its own
and listening locally: updated the same way, its tables compared before and after, and deleted afterward.

What an update does on the way (the page that waits, the restart) is done by the version being replaced, so
a change to those parts is first seen at the update after the one that carries it.

**3. Releases that should be refused.** Once per change to the updater or to signing. Copy the folder the
releases are in, point a scratch copy's update address at the copy, and see `./geneseeer update --yes` refuse,
with nothing changed, each of: the binary with a byte added (it no longer matches the signed description);
`latest.json` with one character changed (it is no longer what was signed); `latest.json.sig` deleted. Over
https, the stand-in gets each thing wrong on its own, with nothing copied: `--fault byte`, `size`, `signature`,
`http`, `missing`, `loop`, `drop`, `stall`, `trickle` and `silent`, and `--latest` with an older release's tag; with
`chunked` or `unsized`, it sends the program in two other ways a copy must take as well. The top of
`github_like.py` says what the copy must do with each, by `./geneseeer update --check`, by `./geneseeer update
--yes`, and by Check for updates and Update on the Server page.

**4. As a service.** Once per change to the unit (`geneseeer service`), to restarting, or to the updater. With
a scratch copy of the previous release in a folder that is not under `/tmp`, and a newer release waiting (in a folder
that is the copy's update address, as in step 2):

    python3 testing/service.py /path/to/the/scratch/copy

runs it under this account's own systemd with the unit's settings; no sudo, and nothing is installed. Then:

- its Server page shows **System service: Yes**; after Check for updates it says that it cannot replace its
  own program, names the command to use instead, and offers no Update button;
- **Restart** on the Server page brings it back within about ten seconds, and
  `systemctl --user status geneseeer-try` shows that systemd restarted it;
- `./geneseeer update` in the copy's folder, from a terminal, installs the release, and the service comes back
  as the new version;
- `python3 testing/service.py --stop` stops it, and the last line of its `geneseeer.log` is "Stopped."

This does not show the three things only the system's own systemd gives (see the top of `service.py`): for
those, install the unit on a machine where that can be done.

**5. On other systems.** Before a release that changes how the program is built, started, installed as a
service or updated, and before any release that is to be called finished. On a machine with QEMU, KVM and
xorriso (no sudo, nothing installed; about eight gigabytes of images, fetched once):

    python3 testing/distros.py --old PREVIOUS-BINARY --site FOLDER-OF-RELEASES --source NEWEST-SOURCE.zip

starts each system in the list at the top of `distros.py` as a virtual machine that is thrown away afterward,
and in each one, as an ordinary account: runs the previous release and walks through it; installs it as the
system service, for real, with the unit it writes itself; checks the service's confinement, its restart, port
80, an update to the newest release with the command, HTTPS of its own on port 443 (a certificate made there with
`openssl`, where the system has it) with its redirect on 80, restarted and stopped and each timed, releases that
must be refused, and its start when the machine restarts; then runs the newest source with the system's own
Python, and its tests. The top of
`distros.py` says exactly what, and a table of what each system did is printed at the end. A dozen systems,
four at a time, take about twenty minutes.

**6. Then** the installations in use update themselves, each after `./geneseeer backup`: through the Server
page, or with `./geneseeer update`. Afterward, look at the Activity page and `errors.log` of each.

## What none of this covers

- The systemd unit (`./geneseeer service`) is installed for real only in the virtual machines of
  `distros.py`; `service.py` shows its confinement and its restarts on this machine, but not its account,
  its leave to use ports 80 and 443, or its start at boot.
- Only 64-bit x86 Linux is tried. There is no build for ARM (a Raspberry Pi) and none for systems whose C
  library is not glibc (Alpine): there the program can only be run from the source.
- The tray icon needs a desktop; the build only checks that what it loads is in the binary.
- HTTPS is tested with a certificate the tests make for themselves as they run, with the `openssl` command
  (where there is none, the tests that need it say they were skipped), not with a real chain or a real proxy in
  front.
- An update over HTTPS is tried against a stand-in for GitHub on this machine (`github_like.py`, which
  `automated/test_update.py` uses too), with a certificate authority of its own. Against GitHub itself it is
  tried once a release is posted (`deploy/RELEASING.md`).

## What has gone wrong before

Worth knowing when deciding what to try. Nearly everything the automated tests missed was where two parts
meet, or was something only a browser shows:

- one part writing something and another reading it, each tested against a hand-written example of the
  other (a log line's format; a setting saved by one page and silently reset by the next save of another);
- something typed and then something dragged, or the other way round, with the wrong one kept;
- one class name used for two things, putting every list's headings out of line;
- a tick box hidden inside its label but placed against the page, which made every page with a long list
  scroll sideways (found by the crawl, not by any test);
- a check on input with gaps that a table of good and bad examples would have shown at once;
- a test named for a guard that still passed with the guard deleted;
- a server started one way (in a terminal) behaving differently from one started another (in the background);
- a page that fetched another page to see whether the server was back, and so used up the message that page
  was about to show;
- a page that sends the whole of one thing (a person, a model, a tab of settings), left open while someone
  else changed that thing, putting it back as it had been; and a row of something deleted meanwhile answered
  "Saved". Both were met again where no list of pages reached: what Downloads has open at its own level (a file,
  a folder, a tag) stood in the panel, outside the list's rows, and was sent whole with no mark; and Settings'
  lists had the rows and not the check. A level that is edited goes into `test_forms.py` as a page does;
- one name given to two things once more, by a fix: a property of one piece was named as a color of the
  design core is named, which would have taken the edge off every box in that piece (`test_design.py` now
  refuses it);
- a fix that broke what stood beside it, three reviews running: a menu dropped for "a list of one" that
  counted the wrong things; a page brought back by the Back button carrying a mark from before its own save;
  a refusal that was right, and then left no way past it. The fixes of a review are reviewed too;
- a check that could not fail: an `or` that was always true, a string the page never writes, a refusal that
  came before the thing the test was named for;
- a change saved and nowhere noted: what a save changed on People, in the catalog and in Settings was not in
  the activity log, which nobody saw until a check's own changes were looked for there;
- what a check reported that was the browser's own doing and not the page's: a Firefox that comes with a
  content blocker says the page refused the blocker's script (the policy at work), and a Firefox with no
  display never has the keyboard, so that where the keyboard stays after a click can only be tried in a
  Chromium;
- what is dragged, drawn again under the pointer that is dragging it: the map library ends such a drag without
  a word, so nothing was saved and nothing put back. Anything that redraws handles (a zoom, another thing
  opened) has to be tried in the middle of a drag, and a drag in the middle of each of those;
- a drag taken for finished when it had only begun: the library reports an edit the moment a new corner is
  added, which is also how the drag that pulls it out of a wall begins, and saving there drew the room again
  under the drag;
- the two browsers disagreeing about the click after a press: let go over something else, a Firefox clicks
  there and a Chromium does not, so a press that was meant to do one thing only also opened whatever lay
  under where it ended;
- a check that drew by the pixel and had level walls by luck in one browser and slanted ones in the other
  (pointers land on whole pixels there). What must share a line is clicked on that line, or caught on
  something that is already on it;
- a finger that moves less than about fifteen pixels has tapped, and the page is told of no move at all;
- a check's own leftovers: a run that stopped half way left its room behind, and the next run's "it is
  written on the map" was true of the leftover. What a check makes is swept in a `finally`, by what it is;
- the other mouse button, pressed while something is dragged: the map library takes any press for the start
  of a new drag and any letting go for the end of this one, and ends it without a word. A drag is tried with
  a second button, a second finger, a key and the wheel in the middle of it;
- something made unpressable so that it could not be used for a moment: the press fell through to the map
  under it, which let go of the very thing. What is not to answer a press takes the press and does nothing;
- one mark lying over another: a wall's handle on a short wall covered the corners beside it and was taken in
  their place, which only showed when a check pressed a corner where it stood;
- a check that did not send what it was about: a finger played by the driver is never taken for a long press,
  so "after a long press" was the same drag with a pause; and a check of "nothing happened" with nothing
  beside it to show that something would have. What a check is about is sent by hand if need be, and a
  check that nothing happens has a twin in which the same thing, unhindered, does;
- permissions checked by what a login may CHANGE and not by what it may SEE: an editor of People not shown some
  buildings took people out of their rooms there by saving a phone number (the page sent the rooms it
  showed, and the save dropped the rest); an Inventory editor changed lines in carts it was not shown; a refused
  save named files the login could not see; the answers to a room or a device saved from the map carried what
  the same login's floor did not. Every path that writes, and every answer to one, goes through what the login
  is shown; a review of a role model looks at each of them for that;
- a role stored as the page could never save it (one that edits the map without being shown the addresses,
  made by a script): the page of roles, drawing it as it applies, began with a change to save, and the server
  would have handed that role forms with the addresses blank, which a save would have cleared. The crawl found
  it, as a page that asked before it could be left. No permission brings another with it now,
  and every write leaves what the login is not shown as it was (`access.writable`): a form with a field left
  blank because the login is not told it cannot clear it;
- a browser profile made new for a run: in a new LibreWolf profile, Alt pressed half way through a drag reached
  the page only with the next move of the pointer, so the line under the map still said what it said before.
  The profile the runs had always used did not; when a check of a key fails in Firefox alone, try it there
  before suspecting the page;
- two steps begun faster than the server answers, each worked out from how things stood before the first:
  one of them was lost. And Save pressed while a change was still being worked out counted that change as
  saved and never sent it: it was gone at the next look, with nothing said. Slow the browser's network, and
  do the second thing before the first has landed.
- what a request read before it took its turn to save, used once it had it: a folder, or a person, deleted by
  another save in between, and what was being added to it was refused in Django's own words ("folder instance with
  id 17 is not a valid choice."). What a save adds to is read again inside the save; the test plays the other
  save between the read and the turn (the page's `save_from`, wrapped), as two threads showed it.
- data made private to one person (their files) after it had been shared by role: what had moved it harmlessly
  before (merging two entries for one person, deleting someone, the map dropping a name taken out of its last
  room) now handed one person's files to another login, or deleted them unseen. When something becomes one
  person's, look at every path that moves or deletes what holds it, not only those that show it;
- a login refused at every request but its session kept: turning email logins off, or one login, shut its
  sessions out, and turning it on again let them back in. A login let go of has its sessions ended (and one
  that is still refused ends at its next page); the check is the old session tried after the login is let in
  again, not only while it is shut out;
- a view's context naming something every page is told: a role's page passed `guest` (which role it showed),
  and the bar read it as the login being a guest. Look at a page as the admin it is drawn for, after a new name
  goes into its context;
- a check that cannot fail: a test that asserted a message with the expected words appended to it, and tests of
  guards that went on passing with the guard removed. A reviewer took each guard out in turn and re-ran them.
- a check made on one thing and its result applied to another: a backup's seal checked
  through a cache that knew its settings file only by its time (set back, a swapped file passed), and the file
  read again to be applied after the check. What a guard checks is the very thing that is used, read once;
- state kept where it outlives what it was about: list widths remembered for a page whatever was on it (Edit on
  or off, a list hidden in a closed row, which measures nothing), and a map marker marked on its element while
  Leaflet makes a marker anew from its options whenever Layers puts it back. A guess from another visit is
  measured before it is believed, and a mark goes where the thing is remade from;
- a line tidied into two: `const shown = d && m.get(d.id)?.el()` became `const marker = d && m.get(d.id)` then
  `marker?.el()`, and for a jack or a room `d` is `false`, which `?.` does not stop at: choosing one threw, and its
  panel never opened. No review saw it; the map check did, at the step after. `?.` stops only at
  null and undefined;
- an update that changes nothing but the record of what was done (steps taken into one, 0001_start, recorded
  under its name): no backup was taken, as nothing was waiting, and the version before then refused the data;
- a template comment over several lines, `{# ... #}`, which Django prints as text (met twice, the second time in
  the page's head): there the text ended the head where it stood, was drawn at the top of every page, and took
  the paint hold and the stylesheets after it into the page. No check looked for text outside anything; the map
  check failed instead, its clicks landing a row off. Longer comments are `{% comment %}`; test_design refuses a
  comment left open at the end of its line, test_access text in the head, and the crawl text drawn outside anything.
- the same `?.` again, where only some people go: `const row = was && !calm.matches && panel.querySelector(...)`
  is `false` for whoever has asked their system for less movement, and `row?.querySelector` then throws. In a
  building with several floors, whatever was opened from its floor was drawn and then left unwired. It went out in
  1.0.0: no check was ever run with less movement asked for. The map check now opens a room that way;
- a listener that takes by an attribute's name what is another thing's: the floor's lists were first asked for by
  `data-kind`, which a photo box and a box with a model picked carry too, so a click on Add a photo left for the
  floor. A reviewer saw it; the map check then failed at its photo step. What a new listener listens for is
  searched for first, and has a name of its own (`data-listed`).
- something added to what a click does, tried only on the clicks it was meant for: a click on a room, a device or a
  wall jack was made to bring the map in on it, and a click with a tool in hand is such a click too. A room drawn
  against another had the map zoom in under its first corner. The map check found it, in its room steps, and not
  where it looked: the steps before had failed first, because they took the map to stay where a click left it.
  When many steps fail at once, the first is read to its cause before the rest are believed; and whatever a
  handler is given to do is tried with each tool in hand.
