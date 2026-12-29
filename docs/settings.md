[Geneseeer](../README.md) › [Documentation](README.md) › Settings

# Settings

Where an admin sets up the installation: who may log in and what they may do, its buildings, its types of device and
room, its look, its backups and its server.

**On this page**

- [Sections](#sections)
- [Server settings](#server-settings)
- [The lists](#the-lists)
- [What Edit is for](#what-edit-is-for)
- [Saving](#saving)

## Sections

Settings is in the bar at the top, for admins (on a phone, in the account menu), and opens on Users & permissions.
Each of its seven sections is a page; the panel lists them all, the one open full size (on a phone the others fold
behind its heading, as on every page: tap it for them):

| Section | Contents |
|:---|:---|
| **Users & permissions** | What Settings opens on. Everyone who can log in and what they can do, on one page: **Waiting for approval** (while anyone waits: accounts set up while new ones wait for approval, with **Approve**, **Deny** and **Approve all**); the local accounts, each a row that opens onto its permissions (its role, a new password, and every permission); email logins and guest access, each turned on in its row, which opens onto what they can do (for email logins, their default email domain, whether new accounts wait for approval, and how many have set up their accounts); **File access** (who each collection's files are for by default, a line to each: Public, Signed in or Admins only, and in the network only or not; a change says how many files it changes, and asks for your password); **Admin upload limits** (how large one file an admin adds may be, and how much each admin's files may take); login security (failed-login lockout and session length); active sessions. |
| **Buildings** | Buildings, floors and tracing images, and which buildings are hidden. One row to a building, with how many floors, rooms and devices it has; the arrow at the head of a row opens the building's floors. A building with one floor shows no floor names; add floors and the map's panel lists them under the building. An empty floor can be deleted, but never a building's last. A building's **map file** is exported by the download button in its row, and one is imported from **Add building** (**Import a map file**; a preview comes first) |
| **Types** | The types of device and the types of room, a list each; the switch at the head of the list goes from one to the other and says how many there are of each. **Device types:** name, icon, color and default connection of each type (what a new device starts with, and takes when it is changed to the type while its connection is still its old type's; in a new copy, computers, printers, displays and Apple TVs start on Wi-Fi, projectors, UPSes and Other not networked, network gear, cameras and phones wired; one that starts on Wi-Fi starts with DHCP on, unless its type has a **Link**), and what it **behaves as**: device, switch or router (has ports), patch panel, rack (holds devices in numbered units), cart, storage, camera (can show a view cone) or computer (records memory and storage). What it behaves as determines how the app treats the type; name, icon and color are for display only. **Link** says whether the type's devices serve a web page at their IP address, over HTTP or HTTPS, and so start with a link to it (each device can change it, or add links of any kind; a new copy's access points, printers, switches, routers, UPSes, cameras and recorders start as HTTP: what wants HTTPS sends a browser on to it). Which types a login is shown is one of its permissions (Users & permissions). A model's category is the type it is placed as: renaming a type renames that category on the models filed under it. **Room types:** the name and color of each type of room, and what it behaves as (a room, a hallway, an entrance or an outdoor area), which is what cables and camera views go by. A type in use cannot be deleted |
| **Appearance** | The installation's name, its logo (an uploaded picture; the built-in mark otherwise), its main and highlight colors, and the color of each kind of cable. The name and logo appear in the header, on the login page, in browser tabs and on the tray icon. A long name is not cut short: in the bar at the top it is set smaller until it fits beside the logo, and on two lines if it is longer still; where the bar has no room for it (a narrow window, a phone), the logo stands alone. Every shade the pages use is derived from the two colors and kept readable: a color too light for white text is darkened. On a dark page (the **Theme** in the account menu) a dark color is made lighter, its hue kept, until it is seen there, and each cable's color likewise; an uploaded logo that the dark would lose (dark, on a transparent background) stands on a light plate there, as it stands on white by day |
| **Backups** | How the backups stand, the list of them (with **Back up now**, **Upload** and **Sort**; each opens a page of its own), then their **Schedule**, **History**, **Deleted files** (how long), **Contents** and **Locations**, and the deleted files they still hold. Above the list, anything that needs attention, and the backups from earlier versions |
| **Server** | How it stands (with **Restart** and **Shut down**, Edit on), port and host names, HTTPS, [updates](updates.md), disk space, whether it runs as a system service, database integrity check |
| **Activity** | The activity log: logins, changes (with who made them), exports, server events and problems, and beside them the files downloaded or looked at (**Downloads**, by logins and by links, kept in a log of their own so that they never push out the rest: the same file taken by the same login, or from the same address, one line in 10 minutes, the next saying how many more). Searchable, newest or oldest first; **Download logs** saves every log file as one zip |

More on each:

- **Users & permissions:** [Accounts and permissions](accounts.md), and each collection's defaults in
  [Defaults](downloads.md#defaults).
- **Buildings:** which are hidden, and what that means, in [Hidden buildings](accounts.md#hidden-buildings); map
  files in [Map files and catalog files](map-and-catalog-files.md) (the catalog file, which holds the models, is
  Inventory's).
- **Backups:** [Backups and restore](backups.md).
- **Server:** [Running it on a server](server.md) and [Updates and signing](updates.md).
- **Activity:** [The activity log](security-model.md#the-activity-log).

## Server settings

A setting takes effect as it is saved, unless it is marked **Applies after restart**: Session length on Users &
permissions, and on Server the port, Listen on, the time zone, the certificate and its key, and the proxy address. A
setting waiting for a restart shows both its current and saved values. Longer guidance is in each section's **Help**,
at the foot of the panel: the HTTPS setup steps on Server, for example, and how backups work on Backups.

## The lists

The lists in Settings (accounts, buildings, device types and room types) are laid out like Inventory and People: how
many there are, with **Add** and **Sort** over the list and column headings that sort, and plain text until Edit is
on (in Types the count is the switch between its two lists, which says how many device types and how many room types
there are). Adding needs no Edit there either (Add account, Add building or a map file imported as one, a building's
**Add floor**, Add device type, Add room type); changing and deleting what is there do, and so does replacing a
building with a map file's. A list keeps its layout whether Edit is on or off: with it on, a
room type's color is changed in the swatch before its name, and a device type's icon and color by clicking its badge,
which shows what is picked before it is saved. Buildings has its **Hidden** and **Notes** columns where a building is
hidden or has notes, and always with Edit on, where each is something to set. On a phone, where a row is a card, a
building's floors, rooms and devices are said on one line ("2 floors", "150 rooms", "308 devices").

## What Edit is for

With Edit off, a Settings page shows its settings as they stand, to be read, and the buttons that can be used then: no
button is grayed out to wait for Edit. What only Edit can use is drawn when Edit is on: a backup's **Restore**,
**Delete**, note and **Put back**, **Delete them** for the backups of earlier versions, the backup settings, removing a
deleted file from the backups, **Restart** and **Shut down**, **Log out all other sessions** (while anyone else
is logged in), replacing a building from a map file, and installing an update. The note at the head of the panel says
what Edit is for on that page, and where the page itself calls for one of them (a restart that is waiting, an update
that is ready, a map file that would replace a building) the words **Turn on Edit** stand in its place; pressed, they
turn Edit on, and what was on the page is still there.

## Saving

Settings saves only what was changed on the page, like the lists: a Settings page left open in one tab does not undo a
change made since in another, and a change to a building, a floor, a type or an account that was deleted meanwhile is
refused, and says so. (The Server and Backups sections are each saved whole, and a save from one that was left open
while something in it was changed elsewhere is refused, and says so.)

---

**Previous:** [Accounts and permissions](accounts.md) · **Next:** [Map files and catalog files](map-and-catalog-files.md)
