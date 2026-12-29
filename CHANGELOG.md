# Changelog

What each release of Geneseeer changed, newest first. `./geneseeer version` says which one a copy runs.

## 1.3.3: starting connections, and a cart's lines

Released 2026-12-29.

Nothing in the data changes.

- **New devices start with a likelier connection** in a new copy: computers, printers and displays on Wi-Fi, UPSes and
  Other not networked (all of them started as wired). A copy in use keeps its own, on **Settings → Types**, where each
  type's can be changed; devices already on the map stay as they are.
- A new device that starts on Wi-Fi starts with **Assigned automatically (DHCP)** on, unless its type links to a page at
  its IP address (a printer's), where the address is usually a fixed one.
- A device whose **type changes** while it is being edited (chosen at its mark, or brought by the model picked) takes the
  new type's connection (and DHCP) too, as it takes its link. One chosen by hand stays, and so does that of a device with an
  address or its wiring recorded.
- **A model picked into a cart's or a shelf's line** drew its picture in full size until Save, which pushed the quantity
  out of the panel.

## 1.3.2: downloads that pick up where they stopped, and shorter notices

Released 2026-12-23.

Nothing in the data changes.

- **A download cut off picks up where it stopped**, for every file, not only a video or a recording: a browser or a
  download tool asks for the rest and is given it. Each file is sent with its mark (its SHA-256, as the ETag) and the
  time it was added, and the rest comes only if the file is still the same one. A program that checks for a file it
  already has is told so, and nothing is sent or noted in the downloads log.
- An upload to a disk that filled up as it arrived, or that went past a quota on the data folder's disk, said
  **Something went wrong**; and on pages other than Downloads, an upload let go of as the disk filled was saved as if no
  file had been chosen (a floor plan or a logo "Saved." without it). Every page now says that the disk filled up, and
  nothing of it is kept.
- Changing the **Guest** permissions said that their **Max file size** and **Storage quota** had changed too ("5 GB → False
  GB"), and saved both as 0. Guests add no files, so neither is theirs: the notice leaves them out, they are left as
  they are, and an account made Custom from the Guest preset starts with sizes that let it add a file.
- **What a save did** is told of in fewer words where permissions, guest access, email logins or approval change: the
  notice is read in passing. More than a few changes are counted, and **Settings → Activity** lists each of them.

## 1.3.1: the server's addresses

Released 2026-12-21.

Nothing in the data changes.

- **Settings → Server** lists each of the server's addresses once: one that was also saved under **Extra names** was
  listed twice.
- **The `.local` name** of a server whose own name has a dot in it (`maps.example.org`) is the one the local network
  knows it by, `maps.local`. The whole name with `.local` after it was listed, which nothing answers to, and the name
  that does work was refused (**Request not accepted**).
- An address that reaches only what is on the same cable (`169.254…`, a server's link to its own management port, as a
  rule) is no longer listed as one that works from any computer.

## 1.3.0: Backups, Settings in seven sections, file icons, tags, and guests in Downloads

Released 2026-12-20.

Nothing in the data changes. Backup settings start as a new copy's: every day at 2:00 AM, with everything in them,
and a **History** of 1 year; set them again on Settings → Backups if yours were otherwise. Backups made by earlier
versions are left as they are, outside the new list: Settings → Backups counts them and can delete them all, and one
is restored by going back to the version that made it (read
[Backups from an earlier version](docs/backups.md#backups-from-an-earlier-version) first: the older version thins
scheduled backups its own way). Data from the test versions before 1.0 is no longer read: a
copy still on one updates to 1.2 first.

- **Backups** have a page of their own, Settings → Backups: when the last one was taken and what has changed since,
  whether they were verified, the room they take, and the list, each saying what changed from the one before. Each
  backup opens a page of its own: what is different now, building by building, and how long it is kept. Upload only
  adds a backup to the list; it is restored from its page.
- **A backup only when something has changed,** on a **Schedule**: every hour, or every day, week or month at a time
  you choose (every day at 2:00 AM unless changed). **Back up now** says so when nothing has.
- **Backups thin out by age** where a number of them was kept: every backup for 2 days, one a day for 2 weeks, one a
  week for 2 months, then one a month for as long as **History** says (3 months to for good). One taken manually,
  uploaded, or before a restore, an update, a building replaced or an import is kept a month at least, and **Keep**
  holds any backup until it is deleted.
- **Deleted files** stay in the backups for as long as you choose (7 days to the whole history; 30 days unless
  changed), listed on Settings → Backups with where each was. **Put back** puts one back where it was; **Remove**
  takes one out of every backup at once.
- **Put back** on a backup's page brings back one building as it was then, or the models list (models deleted since
  are added again, those changed are set back, none is deleted), leaving everything else as it is: someone based in
  another building stays there, and the models a building's devices used come back as they were. How things stood is
  backed up first. After a restore, Put back from a backup taken before it finds buildings, people and files by their
  names.
- **Verified:** each backup is read back as it is written, and every copy of every backup each night. A damaged one is
  repaired from a sound copy where there is one, and the page says which and what to do.
- **What a backup holds:** pictures, device and model files, and Downloads can each be left out (in 1.2 they were one
  part), as settings and the activity log can. The database, every building as a map file and the models list are in
  every backup, and a backup's page downloads one building as a map file, or the models list as a catalog file, as
  they were then.
- A building replaced from a map file is still the same building: links to it still open it.

- **Settings** has seven sections where it had nine, and opens on **Users & permissions**. Device types and room types
  are one section, **Types**, with a switch between the two lists. The Files section is gone: a building's map file is
  exported from its row on **Buildings** and imported with **Add building**, which shows what is in the file before
  anything is imported; the catalog file is exported and imported on **Inventory**. The old addresses of Settings'
  pages (`/settings/users/`, `/settings/roomtypes/`, `/mapfiles/`) are no longer pages.
- **Guests in Downloads:** with guest access on and guests given Downloads, a public folder's link opens it in
  Downloads for anyone, without logging in: they come in as a guest. The link is the folder's own address, so it keeps
  working as long as the folder stays where it is and public. A guest sees only what is public: never files for people
  signed in, which a guest given Downloads could see in 1.2, and from outside the network nothing kept in it. With
  guest access off, links work as before, and a folder's page by its link has a **Log in** button. Guests given
  nothing at all are not let in, so guest access is turned off then, and stays off until they are given something.
  Guests only download: they are never given Manage of the files, have no upload limits, and a login given the Guest
  permissions manages no building's files.
- **File icons:** a file with no picture to show has an icon for its kind (a document, a spreadsheet, an archive, an
  installer, a video and so on) instead of its ending in letters.
- **Tags** work as they do on a Mac: choosing one lists every file and folder that has it, in the folders under too,
  each saying where it is. A tag's square shows a white icon on every color.
- **Copy link** says what the link does in a small note by the button, which goes away by itself. The heading of
  what is open in Downloads has a small link button at its end, so a collection, a building's directory, a model, a
  device, a folder or a tag chosen there (with what it is chosen in) can be linked from where you are.
- **Fixed:** a page shorter than the window had no scrollbar, so going to a longer page shifted everything sideways;
  it keeps the scrollbar's track now. On a phone, the count of accounts waiting for approval was cut off at the top.
  A backup being thinned out or deleted when the server stopped (a power cut) could be left half removed: listed as
  damaged, or taking room where nothing would find it. It now leaves the list first, and any rest goes at the next
  backup.
- **Fixed, in permissions:** Settings could be given to the Email logins preset, which handed an admin's powers to
  everyone in People with an address and stopped anyone new from setting up an account: neither preset is ever given
  it now, whatever a copy holds. Changing an admin's upload limit in their window made them Custom: an admin's window
  no longer shows the limits, which are the Admin upload limits. **Exports** is offered once there is a list to export
  (Inventory or People), a login's upload limits are at least 1 GB, the Access column counts **My files**, and the
  Email logins row says so when their permissions open nothing.
- **Fixed, elsewhere:** an **Address for links** that this server does not answer to made every copied link fail; Save
  now says so. From outside the network, **In the network only** (a file's, a folder's or a default's) could be unticked, and then the whole Save was
  refused; it can't be now. Restore offered to restore server settings from a backup that holds none. Deleted files
  showed a "Kept until" date later than the backups holding them, and a time even where backups hold no files.
  Downloads' Help gave upload limits to logins that can't upload.

## 1.2.0: dark mode, file previews, and every page gone over

Released 2026-12-14.

Nothing in the data changes, and no setting. An update from any earlier release keeps everything as it is. The data
folder gains `cache/`, copies of pictures made for showing, which is in no backup and safe to delete.

- **Dark mode:** **Theme** in the menu under your name is Auto (as the device is), Light or Dark, remembered by each
  browser. The map is dark too, with each room's and cable's color kept apart from the next. What is printed is always
  light.
- **Previews:** a file opened in Downloads shows what is in it: pictures, PDFs, videos, recordings, text, sheets
  (.csv) and the names of what a .zip holds. Whoever may download a file may look at it; a password is asked first.
  The text of a device's or a model's file, and any private key, waits for **Show contents**. Two arrows, or ← and →,
  go to the file before and after. A picture is its own small icon wherever files are listed.
- **Links to files** open a PDF, a picture, a video, a recording or a .txt file in the browser, where they downloaded
  it. Anything else is downloaded as before, and the Download button always downloads.
- **Cards in Downloads:** Cards or List, as in Inventory, each file under its picture.
- **The map:** a marker shrinks with its room as you zoom out, and a room's name finds a clear place in it. A room
  that is clicked is brought in close, however large it is. Camera views are faint until the camera is pointed at or
  opened. The legend is a button until it is pressed, on a phone too, and Layers on a phone leaves the map in sight.
- **Print** on the map asks first: the paper, which way up, and what goes on the page (the legend, the room list,
  devices, cables and so on). The tracing image is left off unless it is checked. Every room is named: smaller, up a
  narrow room, or by a number or letter that the room list explains, under the plan or on a page after it.
- **Search** lists what it finds in groups (rooms, devices, people, models, files and so on), each drawn as it is
  everywhere else, with what you typed marked. A device is found by what it is ("printer"), and a room as it is said
  ("room 111").
- **Lists** show only the columns that say something, stay tables for as long as they fit, and keep their buttons in
  place whatever is filtered. **Show all** stops at 2,000 rows; exports still have everything.
- **Editing** no longer makes a list jump: what you read stays where it was. No box hides what you are changing: notes
  and long names are shown whole as they are typed, and notes keep their line breaks. A person's room can be typed as
  its number alone. Merging one person or model into another asks first, as deleting does, and the note of a save that
  added someone or something has a link to it.
- **On a phone,** what a page is for comes first, and its Help after it. A list is easier to press and to read.
- **Settings** shows the buttons you can use, and marks only what waits for a restart.
- **The login page** has a button for each way in: **Log in**, and **Continue as guest** where guests are let in.
- **Faster, and lighter:** scripts and styles are compressed once, and large files go out in larger pieces, so that
  pages no longer wait while others download, nor while a very long list is exported. In use, the program holds about a
  quarter less memory on an ordinary computer, and three quarters less on a server with many processor cores. A login
  that can only look at the map no longer loads the drawing tools, and every movement keeps one set of timings.
- **Fixed:** the Download button of a file with a password saved the page that asks for it, under the file's name. A
  floor being drawn by hand could not be zoomed out, or moved aside, past the rooms it had. On a phone, turning Edit on
  and off could leave the map 48 pixels off. Less movement, asked of the system while the map was open, was not heard
  until the next page. A device or a model with an admins-only file on it could be deleted, file and all, by a login
  that manages device files; only an admin can now. The address of an admins-only file, typed in other letters, no
  longer tells anyone that there is one. Giving a folder a password was asked as opening it "to anyone with its link";
  the question names the password now. A device plugged into a switch that a login is not shown said "Port unknown";
  it says why now. Asked for a page's headers alone (a HEAD request), the server sent the page after them, and spoiled
  what was asked for next on that connection.

## 1.1.0: links of any kind

Released 2026-12-11.

From using it. Nothing in the data changes, and no setting.

- **A device's links** (it was **Web interface**) can be of any kind. `ssh`, `telnet`, `smb`, `vnc` or `rdp` alone
  is that kind at the device's own address (`ssh:2222` at another port), and a whole address of any kind is kept as
  typed (`smb://files/scans`, `mailto:`, `tel:`). A web page opens in a new tab; any other link opens in the program
  the computer has for it. What is not an address (a share's `\\server\path`, a note) is kept as text. Each link
  has a copy button. Refused: what a browser would run rather than open (`javascript:`), a password in an address,
  more than 200 characters.
- **Settings → Device types:** the column is **Link**, and says what it does: the web page a type's devices start
  with, at their IP address.
- **Snapping:** a device or a wall plate dropped near another's line snaps into line with the nearest one, in its
  room or just across a wall (two displays back to back on a shared wall), where it took only its own room's. Hold
  **Alt** (**Option** on a Mac) as you let go to turn snapping off; the foot of the map says so while it is dragged.
- **A new copy** starts with one device type **Cart**, in place of Chromebook Cart and iPad Cart. A copy that has
  those keeps them.

## 1.0.2: outdoor areas off to begin with

Released 2026-12-07.

A small release from using it. Nothing in the data changes, and no setting.

- **The map** opens on the buildings alone: **Outdoor areas** in Layers starts off, and is remembered once
  switched on there, as the other layers are. Opening something that stands outdoors still brings them back, for
  that visit only.
- **HTTPS of its own on a port other than 443:** an address typed with `http://` on that port is sent on to
  `https://` at once. It waited ten seconds and got nothing, and the log said only that a write had timed out. It
  is now logged as plain http sent to the HTTPS port (once a minute at most). A server named with capitals
  answers to its name typed either way, on that port and on port 80 beside 443.
- **A server on two networks** knows the addresses of both, its network ports' addresses as Linux lists them: a
  browser on the other network is no longer refused at an address that reaches it, and Settings → Server lists it.
- **Fixed:** `geneseeer catalog import` said "Added 1 models; updated 1 existing models."; it now says what it
  imported as the page does ("Imported 1 new model; updated 2 existing models."). The log's certificate warning
  said "expires in 1 days".

## 1.0.1: the floor's lists, and a device's type and person at the head of its panel

Released 2026-12-05.

Changes to the interface, from using it. Nothing in the data changes, and no setting.

- **The map's front panel:** the counts of rooms and devices are buttons. Rooms lists the floor's room types, and a
  type its rooms with who is based in each; Devices lists the device types, and a type its devices with their
  rooms, wall plates among them for those who edit the map. A type opened is ringed on the map, and what is opened
  from a list has a line back to it. The devices still to trace are listed from **Wiring traced**, no longer on
  the front panel.
- **A device's panel:** with Edit on, its icon is the button that chooses its type, and **Assigned to** stands
  under the model at the head of the panel, where it is also shown with Edit off.
- **A click on the map** on a room, a device or a wall plate brings the map in on it, as its row in the panel
  does. Already that close, the map stays where it is.
- **People:** the Name heading sorts by last name, then by first name, each both ways. With Edit on, the list's
  boxes have room for an address, a building's name and a room's.
- **Inventory:** sorted by Assigned to, the list goes by last name, as People does.
- **Fixed:** with the system set to reduce motion, in a building with several floors, a room or a device opened
  from the floor ended in a script error, and its panel was left half set up.

## 1.0.0: the first public release

Released 2026-11-28.

The first release published here, with its source. In it:

- **The map:** floor plans with rooms and outdoor areas; devices placed by model; wall jacks; cable runs, drawn
  by hand or routed to the wiring closet; racks, carts, storage and stacks; cameras with their field of view.
  Moves and edits wait for Save, and Undo takes them back one at a time.
- **Inventory** of every device and item, with a catalog of models, and **People** by building and room. Lists
  export to Excel, CSV and PDF, and contacts import and export as vCard or CSV.
- **Downloads:** general files, each building's, each model's and device's, and each login's own, in folders
  with tags. A file or a folder is shared by its link: public, with a password, or for those who log in.
- **Accounts:** local accounts, email logins that people set up themselves and an admin approves, and a guest,
  with roles and permissions checked on the server. Buildings can be hidden.
- **Running it:** one binary for 64-bit x86 Linux, or the source with Python 3.10 or newer; a systemd service;
  HTTPS with a certificate of its own, or behind nginx or Caddy; scheduled backups, downloaded and restored as
  one file; updates from this repository's releases, installed only when signed by the publisher.
- **Sample data:** Demopolis Public Schools, a made-up district of 35 buildings and 1,883 people, as
  `geneseeer-demopolis.zip` with the release.
