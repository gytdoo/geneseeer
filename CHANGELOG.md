# Changelog

What each release of Geneseeer changed, newest first. `./geneseeer version` says which one a copy runs.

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
