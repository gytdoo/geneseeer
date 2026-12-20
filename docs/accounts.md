[Geneseeer](../README.md) › [Documentation](README.md) › Accounts and permissions

# Accounts and permissions

Who can log in, and what each login may open, change and be shown.

**On this page**

- [Roles](#roles)
- [The permissions window](#the-permissions-window)
- [Permissions](#permissions)
- [Email logins](#email-logins)
- [New accounts wait for approval](#new-accounts-wait-for-approval)
- [A login's own files](#a-logins-own-files)
- [Who is shown whom](#who-is-shown-whom)
- [Hidden buildings](#hidden-buildings)
- [Someone not logged in](#someone-not-logged-in)
- [Local accounts](#local-accounts)

## Roles

Every page asks for a login, but for a file or folder shared by its link (see
[Links and access](downloads.md#links-and-access)), or a page of Downloads a guest has, where guests are given
Downloads ([Guests](downloads.md#guests)). Every login has a **role**, which says what it can open, change
and be shown:

| Role | Can do |
|:---|:---|
| **Admin** | Everything, Settings among it. It cannot be changed, and there is always at least one: an admin's own role is changed only by another admin. Admins are local accounts |
| **Email logins** | What everyone who logs in with their email (below) can do, unless an admin gives one permissions of its own. To begin with: the map, with only its access points, printers and phones; People, with email addresses and without phone numbers; General, in Downloads. No files of their own (My files) until an admin turns them on, no Inventory, no network addresses, no device files |
| **Guest** | The **Continue as guest** button on the login page, without a password, when guest access is on (Settings → Users & permissions; off by default); given Downloads, a public folder's link lets anyone in as a guest too. To begin with: the map, of every building that is not hidden, and no device type until one is checked. It is never shown a hidden building, is told who is in a room (on the map, or found by the search) only once it is given People, and of the files it is given has what is public, never what is for people signed in ([Guests](downloads.md#guests)). Guests given nothing at all are not let in: guest access is then off, and turning it on waits until they are given something |
| **Custom** | Permissions of its own, for one login: what it had, with the changes made to it |

## The permissions window

Settings → Users & permissions lists the local accounts. A click on one opens its permissions (changed with Edit on): its role at
the top, and every permission under it. Choosing Email logins or Guest shows what that role can do; changing any
permission of a login makes it **Custom**, its own.

The two shared presets are changed in their own rows, below the accounts, beside the switch that turns each on: the same
window, with **Reset to default** in place of the choice of role. What they are given, whoever has them is given at
once.

A guest can be given anything but Settings, Hidden buildings, My files and Manage of the files, which anyone could
then have: its window does not offer them (Downloads and Devices & models are None or Download, and it has no upload
limits), and a local account given the Guest preset is not given them either.

> [!WARNING]
> Settings is an admin's power: whoever has it can make themselves an admin, so a login with Settings is shown every
> building, hidden ones too, and its other permissions limit what its pages show, not what it could reach.

## Permissions

![Settings, Users & permissions: what email logins may do, page by page and file by file](screenshots/permissions.png)

| Permission | What it lets a login do |
|:---|:---|
| **Map**, **Inventory**, **People** | None, **View**, or **Edit** (change it, with Edit switched on) |
| **General** (Downloads' files tied to no device or model) | None, **Download**, or **Manage** (add, change and delete them). Download is also what reads the buildings' directories, which only their managers and the admins change |
| **Devices & models** (Downloads' files: a device's own, and those for every device of a model) | None, **Download**, or **Manage**. A login without them is shown no sign of them |
| **My files** | Files of its own in Downloads, which it manages: an email login's are its person's, a local account's its own. Off for every new login and preset (an admin turns it on); turned off, a login's files are kept, out of its sight, for the admins. An admin's is a switch of its own in its window, which leaves it an admin |
| **Max file size**, **Storage quota** | How large one file it adds may be, and how much the files it has added may take, in GB, at least 1 (the quota empty: no limit). Email logins start with 5 GB and 50 GB. Guests have neither: they add no files. An admin's window does not show them: admins' are set on Settings → Users & permissions, under **Admin upload limits**: 100 GB a file, and no limit in all, as a copy starts |
| **Hidden buildings** | The buildings set to hidden on Settings → Buildings, and everything in them. Admins, and any login with Settings, always see them; the guest's window does not offer it |
| **Notes, photos and serial numbers** | Notes of devices, rooms and people; photos of devices and rooms (a person's photo goes with People itself); serial numbers; camera views |
| **Wiring** | Wall jacks, cables, patch panels and switch ports |
| **Network addresses** | IP and MAC addresses, subnets, gateways, and the links to the pages devices serve |
| **Email addresses**, **Phone numbers** | Of people |
| **Who has what** | The devices assigned to people, and what they carry |
| **Exports** | Inventory and People lists as Excel, CSV or PDF; offered once Inventory or People is |
| **Settings** | Everything an admin can do there: accounts (so a login with it can make itself an admin), backups, everyone's own files (Users, in Downloads), every building, hidden ones too. Give it as you would Admin. Neither preset is ever given it: anyone can be the guest, and the Email logins' are everyone in People with an address |
| **Device types** | **Every type** (those added later too), or the types checked |

No permission brings another with it: a login that edits the map without being shown the network addresses changes
what it is shown and nothing else, and its saves leave the addresses as they were. Who may have a file is said by the
permissions and by the file's own access (Downloads, [**Links and access**](downloads.md#links-and-access)), and a
device's own files go with the device as well.

> [!NOTE]
> Permissions are enforced on the server for every request (`inventory/access.py`), not by hiding page elements.

## Email logins

With email logins on (the switch in their row on Settings → Users & permissions; off by default), everyone in People
with an address of their own logs in with it: the one entered for them, or the default from the email domain set in that
row (an address two people would share is nobody's). Their login is made, renamed and let go of with them as People
changes (so whoever may change People changes their logins' names too, though never a password or a role); it shows them
by their name in People.

Nobody is handed or emailed a password: once an admin has entered someone in People, they **set up their account**
themselves, with **Set up your account** on the login page. They enter their address; while it is a login's that has
no password yet, they choose their password and, if they like, enter their name and phone number and add a photo, and
they are logged in, unless new accounts wait for approval (on by default: below). The page shows nothing People has
for them (nobody has proved yet whose address it is): its boxes start empty, and an empty box keeps what People has.

> [!WARNING]
> Anyone who knows an address that has not been set up yet could set it up first: an admin who hears of it resets that
> password. So a login with Settings, or one that manages a building's files, is not set up there: an admin takes that
> away, and gives it back once they have set up their account. Nor is a login with permissions of its own (Custom),
> unless new accounts wait for approval, below: their Login card says so.

From then on their own page is their **profile** (**My profile** in the account menu, whatever else they may open):
with Edit on, they change their name, address, phone number and photo there, and nothing else. Their address is what
they log in with, so it is never emptied, never made someone else's in People, and, where there is an email domain,
always at it.

A person's page (for an admin) has their **Login** card: their address, whether they have set up their account,
**Reset password** (for one forgotten: it is taken away and they are logged out, and they set up their account again),
their permissions (the same window), or turning the login off.

Local accounts are untouched by any of it, and turning email logins off logs every email login out at once (so it is
done from a local account: an email login is refused it).

No save logs out the login making it: an email login that renames its own entry, on People, its own page or by an
import, keeps the address it logs in with, as its profile does; one that would leave its own entry with no address, or
delete it or merge it away, is refused, and so is a change in Settings that would leave its login with none (the email
domain emptied, or one at which its address is a local account's name): it is made from a local account, or by another
admin.

Anyone logged in changes their own password from the account menu.

## New accounts wait for approval

**New accounts wait for approval** (a switch in the Email logins row, on by default; turned on or off with your
password) closes the gap above: while it is on, an account set up on the login page cannot log in until an admin
approves it. Its person is told so, and which address to log in with once it is approved; logging in with the right
password says it waits, and a wrong one is answered as any is.

What they changed (name, address, phone number, photo) is held with the login, out of People, until an admin decides:
Settings → Users & permissions lists them under **Waiting for approval** while anyone waits (the name they entered,
their address, when and from where, and what they changed beside People as it is now; a **Custom permissions** tag where
approving hands over permissions of the login's own), and their page shows the same on their Login card.

| Action | What it does |
|:---|:---|
| **Approve** | Puts what they changed into People (an address they changed becomes their login's name) and lets them in |
| **Deny** | Discards it and takes the password away, so the address can be set up again |
| **Approve all** | Approves every one the list shows |

Each acts only on what the page showed: one that begins waiting after it was drawn, or changes meanwhile (set up
again, renamed or merged), waits on for an admin to see. Each asks for your password and is a line in the activity
log.

While anyone waits, Settings in the bar (on a phone, the account button) and Users & permissions among the sections of
Settings say how many. Turned off, it approves nobody; turned on, it touches no account already set up; a password reset
waits again; local accounts never wait.

## A login's own files

**A login's own files** (a teacher's documents and videos) are its own: only it (in **My files**, given that
permission: Downloads then opens on them, with the general ones beside them, and an email login's bar calls Downloads
so) and the admins (in **Users**) ever see them, but for one it shares by its link (**Share**, or an access of its
own). No permission gives anyone else's, and only an admin can delete or merge away a person who has some.

## Who is shown whom

People are shown by where they are based: the guest sees the people based in a building it is shown (one not hidden),
and nobody else; any other login sees everyone, and someone based in a hidden building it is not shown is, to it,
based in none.

## Hidden buildings

A building can be set to hidden on Settings → Buildings. A hidden building, and everything in it, is shown only to the
admins (any login with Settings among them) and to the logins whose permissions have **Hidden buildings**; its
directory in Downloads is its managers' as well, as a building's always is. The guest is never shown one. Every other
building is shown to every login, the guest included, as far as its other permissions go: a new building is not
hidden, so with guest access on, guests are shown it on the map at once (with no device type until one is checked). A
building imported from a map file is hidden or not as the file says; replaced from one, it stays as it was here. What
is plugged into a switch there (or into one of a type a login is not shown) says, to a login not shown it, "A switch not
shown to your account", and nothing of which it is or where.

## Someone not logged in

**Someone not logged in** is given nothing but a file by its link, or a folder's page of what it shares, where its
access lets anyone in (Downloads, [**Links and access**](downloads.md#links-and-access)), and is asked to log in for
everything else. Where guests are given Downloads, the address of a page of Downloads that a guest has lets them in as
a guest instead, with what a guest has and no more ([**Guests**](downloads.md#guests)). A login that may not see a
file, the guest among them, is given what the file's link gives anyone. An admins-only file or folder is not there at
all for any login but an admin, as a device's files are not for one without Devices & models.

## Local accounts

Local accounts are managed in Settings → Users & permissions, or on the server with `./geneseeer login NAME` (`--admin`
makes it an admin; a new one has the email logins' permissions; email logins are kept by People instead). An account is
renamed in its username box there, with Edit on; an admin renaming their own account stays logged in, and the files the
account added are then shown as added by the new name.

### What asks for your password

Any change to who can get in or what they can do (adding, renaming or deleting an account, its permissions, a new
password, email logins and their passwords, a person's login, guest access, what email logins or guests can do) asks
for the password of the admin making it, as it is saved, so a browser left logged in cannot be used to create a login
or widen what one can do. The activity log says what changed: which account was given which role (and had which
before), and each permission from what to what.

Downloading a whole backup, restoring or deleting one, putting back a building or the models list from one, removing
a deleted file from the backups, and deleting the backups of earlier versions ask for it too: a backup holds the
accounts. So do:

- adding a place backups are copied to;
- the proxy address (it is believed about each visitor's address, and so about who is paused after wrong passwords);
- the update address;
- the address for links (what every link copied begins with);
- hiding or showing a building.

A login without Settings cannot change or take away the email login of someone who has it, nor delete what holds
something it is not shown (a device or a model with files, someone carrying equipment).

---

**Previous:** [Downloads](downloads.md) · **Next:** [Settings](settings.md)
