[Geneseeer](../README.md) › [Documentation](README.md) › Settings

# Settings

Where an admin sets up the installation: its buildings, its types of room and device, who may log in, its look, its
files, its backups and its server.

**On this page**

- [Sections](#sections)
- [Server settings](#server-settings)
- [The lists](#the-lists)
- [Saving](#saving)

## Sections

Settings is in the bar at the top, for admins (on a phone, in the account menu). Each section is a page; the panel
lists them all, the one open full size (on a phone, behind a button that names it):

| Section | Contents |
|:---|:---|
| **Buildings** | Buildings, floors and tracing images, and which buildings are hidden. One row to a building, with how many floors, rooms and devices it has; the arrow at the head of a row opens the building's floors. A building with one floor shows no floor names; add floors and the map's panel lists them under the building. An empty floor can be deleted, but never a building's last |
| **Room types** | The name and color of each type of room, and what it behaves as (a room, a hallway, an entrance or an outdoor area), which is what cables and camera views go by. A type in use cannot be deleted |
| **Device types** | Name, icon, color and default connection of each type, and what it **behaves as**: device, switch or router (has ports), patch panel, rack (holds devices in numbered units), cart, storage, camera (can show a view cone) or computer (records memory and storage). What it behaves as determines how the app treats the type; name, icon and color are for display only. **Link** says whether the type's devices serve a web page at their IP address, over HTTP or HTTPS, and so start with a link to it (each device can change it, or add links of any kind; a new copy's access points, printers, switches, routers, UPSes, cameras and recorders start as HTTP: what wants HTTPS sends a browser on to it). Which types a login is shown is one of its permissions (Users). A model's category is the type it is placed as: renaming a type renames that category on the models filed under it |
| **Users** | Everyone who can log in and what they can do, on one page: **Waiting for approval** (while anyone waits: accounts set up while new ones wait for approval, with **Approve**, **Deny** and **Approve all**); the local accounts, each a row that opens onto its permissions (its role, a new password, and every permission); email logins and guest access, each turned on in its row, which opens onto what they can do (for email logins, their default email domain, whether new accounts wait for approval, and how many have set up their accounts); **Admin upload limits** (how large one file an admin adds may be, and how much each admin's files may take); **File access** (who each collection's files are for by default, set as the permissions window's choices are: Public, Signed in or Admins only, and in the network only; a change says how many files it changes, and asks for your password); login security (failed-login lockout and session length); active sessions. |
| **Appearance** | The installation's name, its logo (an uploaded picture; the built-in mark otherwise), its main and highlight colors, and the color of each kind of cable. The name and logo appear in the header, on the login page, in browser tabs and on the tray icon. A long name is not cut short: in the bar at the top it is set smaller until it fits beside the logo, and on two lines if it is longer still; where the bar has no room for it (a narrow window, a phone), the logo stands alone. Every shade the pages use is derived from the two colors and kept readable: a color too light for white text is darkened |
| **Files** | Export and import of buildings (map files) and the model catalog (catalog files) |
| **Backups** | The list of backups (with **Back up now**), then their contents, schedule and locations, then restoring from a file |
| **Server** | How it stands (with **Restart**), shut down, port and host names, HTTPS, [updates](updates.md), disk space, whether it runs as a system service, database integrity check |
| **Activity** | The activity log: logins, changes (with who made them), exports, server events and problems, and beside them the files downloaded (**Downloads**, by logins and by links, kept in a log of their own so that they never push out the rest: the same file taken by the same login, or from the same address, one line in 10 minutes, the next saying how many more). Searchable, newest or oldest first; **Download logs** saves every log file as one zip |

More on each:

- **Buildings:** which are hidden, and what that means, in [Hidden buildings](accounts.md#hidden-buildings).
- **Users:** [Accounts and permissions](accounts.md), and each collection's defaults in
  [Defaults](downloads.md#defaults).
- **Files:** [Map files and catalog files](map-and-catalog-files.md).
- **Backups:** [Backups and restore](backups.md).
- **Server:** [Running it on a server](server.md) and [Updates and signing](updates.md).
- **Activity:** [The activity log](security-model.md#the-activity-log).

## Server settings

Server settings are marked **Applies immediately** or **Applies after restart**; a setting waiting for a restart shows
both its current and saved values. Longer guidance is in each section's **Help**, at the foot of the panel: the HTTPS
setup steps on Server, for example, and how backups work on Backups.

## The lists

The lists in Settings (buildings, room types, device types and accounts) are laid out like Inventory and People: how
many there are, with **Add** and **Sort** over the list and column headings that sort, and plain text until Edit is
on. Adding needs no Edit there either (Add building, a building's **Add floor**, Add room type, Add device type, Add
account); changing and deleting what is there do. A list has the same columns whether Edit is on or off: with it on, a
room type's color is changed in the swatch before its name, and a device type's icon and color by clicking its badge,
which shows what is picked before it is saved.

## Saving

Settings saves only what was changed on the page, like the lists: a Settings page left open in one tab does not undo a
change made since in another, and a change to a building, a floor, a type or an account that was deleted meanwhile is
refused, and says so. (The Server and Backups tabs are each saved whole, and a save from one that was left open while
the other tab changed something is refused, and says so.)

---

**Previous:** [Accounts and permissions](accounts.md) · **Next:** [Map files and catalog files](map-and-catalog-files.md)
