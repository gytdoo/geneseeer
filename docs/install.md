[Geneseeer](../README.md) › [Documentation](README.md) › Installing and first run

# Installing and first run

How to get a copy of Geneseeer running, from the download to the first admin account, and what it keeps where.

**On this page**

- [What it needs](#what-it-needs)
- [Install the binary](#install-the-binary)
- [From the source](#from-the-source)
- [First run](#first-run)
- [Commands](#commands)
- [Where it runs](#where-it-runs)
- [Standalone binary](#standalone-binary)
- [App folder and data folder](#app-folder-and-data-folder)

## What it needs

**The binary** needs nothing installed. It runs on 64-bit x86 Linux (glibc 2.27 or newer: Ubuntu 18.04 and later,
Debian, Fedora, Red Hat Enterprise Linux 8 and later and its relatives, openSUSE, Arch; see
[Where it runs](#where-it-runs)). **From the source** it needs Python 3.10 or newer (see
[From the source](#from-the-source)).

Either way, using it takes a current browser: Chrome or Edge 114, Firefox 125, Safari 17 (iOS 17), or newer. Any of
them updated since April 2024 will do.

It asks little of the machine. Tried at the size of a city school district (35 buildings on 56 floors, 6,400 rooms and
outdoor areas, 14,000 devices, 5,700 wall jacks and 1,900 people):

| What | How long it takes |
|:---|:---|
| The largest floor, of 270 rooms and 569 devices, sent to the browser | About a tenth of a second |
| Saving a device | About 30 ms |
| The Inventory list | 0.15 s |
| People | 0.06 s |
| A search | 30 ms |
| Exporting everything at once, the slow thing (with the binary) | 0.6 s as CSV, 2 s as Excel, and 8 s as a PDF of 14,000 rows |

## Install the binary

1. Download `geneseeer` from the [latest release](https://github.com/gytdoo/geneseeer/releases/latest).
2. Make it executable and start it:

   ```sh
   chmod +x geneseeer
   ./geneseeer
   ```

3. Open the setup link it prints: see [First run](#first-run).

A new copy looks for updates at [github.com/gytdoo/geneseeer](https://github.com/gytdoo/geneseeer) when an admin asks
it to (**Check for updates** in Settings → Server, or `./geneseeer update`), and at no other time. The
[standalone binary](#standalone-binary) section has more on the binary, and [Updates](updates.md) on keeping it
current.

On a server, it goes in a folder of its own and runs as a system service: see [Running it on a server](server.md).

## From the source

**From the source** it needs Python 3.10 or newer and nothing else: no database server, no separate web server, no
Docker, no Node. Unpack a release's source (or clone the repository) and run `./geneseeer` in that folder. If it says
`Permission denied`, the tool that unpacked it did not keep it executable (`unzip` and the desktops' archive tools do;
Python's `zipfile` does not): run `chmod +x geneseeer` first. The first run installs the libraries into it, from
pypi.org. (On Debian and Ubuntu, Python's `venv` is a package of its own: `sudo apt install python3-venv` first.)

## First run

```sh
./geneseeer
```

The first run creates the database with a default set of device types and room types, imports anything placed in the
data folder's `start/` (catalog files and map files), and starts the server. The addresses to open are printed. Later
runs start the server directly.

Nobody can log in to a new installation yet, so it prints a **setup link** as well. The page behind the link sets the
installation up in one of two ways:

- **Create the admin account:** it is created and logged in. The map of a new installation then shows how to begin:
  add a building, draw its rooms, place devices.
- **Restore a backup** (an installation moving from another server): drop the `.zip` downloaded from Settings →
  Backups on the page, or choose it (a bare `db.sqlite3` too), up to 250 MB. It is restored at once, as a backup
  uploaded on Settings → Backups is from its page (see [Backups](backups.md)), and you then log in with an account from
  it. A backup with no admin
  account leaves the page there, to create one.

<p align="center">
  <a href="screenshots/setup.png"><img src="screenshots/setup.png" width="300" alt="A new copy's setup page: create the admin account, or restore a backup under Moving from another server?"></a>
</p>

> [!IMPORTANT]
> The link works until there is an admin account, created or restored. Until then it is also in `geneseeer.log` in the
> data folder and on the tray icon's menu (**Set up…**), and the login page says where to find it. Whoever opens it
> can set the installation up, so keep it to yourself until you have.

Out of the box it listens on port 8000 on every network interface of the machine, over plain HTTP. The port, the names
it answers to and [HTTPS](server.md#https) are set in Settings → Server. A copy that can be reached from the internet
should sit behind a reverse proxy: see [Reaching it from the internet](server.md#reaching-it-from-the-internet).

The first admin can also be created on the server, with `./geneseeer login admin --admin`, which ends the setup link
too. The same command resets a password that has been lost.

To start the server on boot, see [The system service](server.md#the-system-service).

## Commands

`./geneseeer help` lists every command.

> [!IMPORTANT]
> Run every command as the account that owns the data folder. A command run as another account (with `sudo`, for
> example) is refused, because the files it would create could not be read by the server afterward.

| Command | What it does |
|:---|:---|
| `./geneseeer` | Starts the server in a terminal, or the tray icon when launched from a desktop |
| `./geneseeer serve [--port N]` | Runs the server in this terminal until stopped. `--port` applies to this run only |
| `./geneseeer tray` | Runs a tray icon with Open map (Set up, until there is an admin), Server settings, Restart and Shut down; while the server is stopped, Start and Quit |
| `./geneseeer status` | Shows whether the server is running, its addresses, the newest backup and any problem with the settings file |
| `./geneseeer service` | Prints a systemd unit that starts the server on boot, with install steps |
| `./geneseeer restart` / `stop` | Restarts or stops the running server |
| `./geneseeer login NAME [--admin]` | Creates an account or resets its password. `--admin` makes it an admin; otherwise an existing account keeps what it may do, and a new one has the email logins' permissions |
| `./geneseeer update [--check] [--yes]` | Installs the latest release from the update address and restarts the server into it (the binary only). It names the address and asks first; `--yes` skips the question, `--check` only reports whether there is a newer release |
| `./geneseeer backup` | Backs up now; where nothing has changed since the newest backup, that one is marked Manual instead |
| `./geneseeer restore FILE` | Restores a backup: a downloaded `.zip`, a bare `db.sqlite3`, a backup folder, or the name of one of this installation's backups. The current data is backed up first. Stop the server first. The backup's own settings come with it (its name and look, Settings → Users & permissions with its admin upload limits, the time zone); with `--with-settings`, its server settings too (port, names, HTTPS, update address; never Listen on or Proxy address): for a server put back in the old one's place |
| `./geneseeer map export BUILDING FILE` | Exports a building to a map file |
| `./geneseeer map import FILE [--replace]` | Imports a building from a map file |
| `./geneseeer catalog export FILE` / `import FILE` | Exports or imports the model catalog |
| `./geneseeer setup` | Installs the libraries, or updates them to the newest releases `requirements.txt` allows (source only) |
| `./geneseeer version` | Prints the version (and, for the binary, the commit it was built from) |
| `./geneseeer licenses` | Prints the licenses of the software Geneseeer is built on |

The tray icon needs a desktop that supports tray icons (KDE and Ubuntu do; plain GNOME does not). Where tray icons are
not supported, `./geneseeer tray` opens Settings → Server in the browser instead. The icon shows the installation's
own logo and name (Settings → Appearance), and follows them when they are changed.

Only one server runs on a data folder at a time: it holds a lock there for as long as it runs, and a second one says
so and stops.

## Where it runs

The binary is built for 64-bit x86 Linux with glibc 2.27 or newer. `testing/distros.py` tries a release on each of
these systems, in a fresh virtual machine every time: the release before it is downloaded, run and walked through page
by page; installed as the system service with the unit it writes itself; updated to the new release with
`./geneseeer update`, which the service restarts into; shown releases it must refuse; and restarted with the machine.
Then the new release's source is run with the system's own Python, and runs its tests. Its last run, in November 2026:

| System | The binary | As the system service | From the source |
|:---|:---|:---|:---|
| Ubuntu 26.04 LTS | yes | yes | yes (Python 3.14) |
| Ubuntu 24.04 LTS | yes | yes | yes (Python 3.12) |
| Ubuntu 22.04 LTS | yes | yes | yes (Python 3.10) |
| Ubuntu 18.04 LTS | yes | yes, with less confinement ¹ | no: its Python is 3.6 |
| Debian 13 | yes | yes | yes (Python 3.13) |
| Debian 12 | yes | yes | yes (Python 3.11) |
| Fedora 45 | yes | yes, installed outside `/home` ² | yes (Python 3.15) |
| Rocky Linux 10 | yes | yes, installed outside `/home` ² | yes (Python 3.12) |
| Rocky Linux 9 | yes | yes, installed outside `/home` ² | no: its Python is 3.9 |
| Rocky Linux 8 | yes | yes, installed outside `/home` ² | no: it has no `python3` |
| openSUSE Leap 15.6 | yes | yes | no: its Python is 3.6 |
| Arch Linux | yes | yes | yes (Python 3.14) |

Rocky Linux is built from the sources of Red Hat Enterprise Linux, as AlmaLinux is; those two were not tried
themselves.

¹ **An old systemd.** The unit asks systemd to confine the service in ways an old one does not know.
`./geneseeer service` asks which systemd it is writing for, leaves out what that one does not know, and names in the
unit what was left out. Under Ubuntu 18.04's (237) that is the list of system calls a service may make and four
smaller protections; everything else the unit asks for holds.

² **SELinux.** Where SELinux is enforced (Fedora, Red Hat Enterprise Linux and its relatives), systemd is not allowed
to run a program that is kept in a home folder. `./geneseeer service` sees this and, instead of writing a unit that
could not start, says how to move the installation: to a folder outside `/home` that the account owns, such as
`/opt/geneseeer`, marked the way the system marks such a place (`restorecon`). Run by hand, the binary works from a
home folder there like anywhere else.

**From the source** it needs Python 3.10 or newer, which older systems do not have: there, use the binary. On Debian
and Ubuntu, Python's `venv` is a package of its own (`python3-venv`), and the first run says so if it is missing.

There is no build for ARM (a Raspberry Pi) or for systems without glibc (Alpine), and none for macOS or Windows; none
of those has been tried.

## Standalone binary

`deploy/build.sh` builds `dist/geneseeer`, a single file of about 23 MB containing Python, the libraries and the app.
The server it runs on needs nothing installed: copy the file over, make it executable and run it. It accepts the same
commands as `./geneseeer` (except the development commands) and keeps its data in a `geneseeer-data` folder beside
itself.

- It runs on 64-bit x86 Linux with glibc 2.27 or newer (Ubuntu 18.04 and later).
- At each start it unpacks itself into the system's folder for temporary files, which must allow programs to run from
  it (most do; a `/tmp` mounted `noexec` does not).
- To move from the source tree to the binary, copy `data/` to `geneseeer-data/` beside the binary.

The binary contains only the program. Everything that belongs to an installation is in its data folder, and device
models with their pictures travel between installations as catalog files (exported and imported on Inventory).
[Development](development.md#building-the-binary) says how it is built and checked.

### Updating the binary

**To update,** use Settings → Server → Updates or `./geneseeer update` (see [Updates](updates.md)). To do it by hand,
put the new file in place by renaming it, then restart:

```sh
cp /path/to/new/geneseeer geneseeer.new && mv geneseeer.new geneseeer
./geneseeer restart
```

> [!CAUTION]
> Copying over a binary that is running fails or corrupts it.

Either way, the database is brought up to date when the new version starts, after a backup of it as it was (listed as
**Before update**). An older binary refuses to start on a database a newer one has changed.

## App folder and data folder

- **App folder:** the source code, or the single binary. Replacing it with a newer version is an update.
- **Data folder:** `data/` inside the app folder, `geneseeer-data/` beside the binary, or the path in the
  `GENESEEER_DATA` environment variable. Updates never touch it.

| In the data folder | Contents |
|:---|:---|
| `db.sqlite3` | The database: buildings, rooms, devices, wiring, people, models and accounts. Everything entered is in this one file; there is no file for each building (a building is taken out as a file of its own by exporting a [map file](map-and-catalog-files.md)) |
| `db.sqlite3.damaged-DATE` | A database that could not be read, set aside by a restore rather than written over. Delete it once nothing more is wanted from it |
| `media/` | Pictures: tracing images, people's photos, model pictures, reference photos and the logo |
| `files/` | Files kept to download ([Downloads](downloads.md)): drivers, installers, firmware, devices' own files, buildings' and people's files. Each is kept under a name of its own; the name it is downloaded as, its folder and its tags are in the database |
| `backups/` | Backups (see [Backups](backups.md)), each laid out like this folder with a `backup.json` of its own: when and why it was taken, by which version and installation, what it holds, and its seal. Each also keeps every building as a map file (`maps/`), the models list (`models.json.gz`), and the pictures and files its database names, each with its SHA-256 (`contents.json.gz`); one that has not changed since the backup before is shared with it, as unchanged pictures and files are. A backup's `marks.json`, where there is one, says what has been said of it since: the type it was marked with, when it was last found to hold the data as it stands, whether it is marked Keep, its note, and the deleted files taken out of it once their time was up. `backups/.lock` lets backups and restores take turns, one at a time, and `backups/checked.json` says when each backup in each location was last verified and what was found wrong with it |
| `hosting.json` | Settings: port, host names, HTTPS, updates, backups, logging in, files' access, and the name and colors |
| `geneseeer.log`, `.log.1`, `.log.2` | The activity log: the current file (up to about 2 MB) and the two before it |
| `downloads.log`, `.log.1` | Files downloaded or looked at, by logins and by their links, kept apart from the activity log so that however many there are they push nothing out of it, and read with it on Settings → Activity |
| `errors.log` | Technical details of errors, for whoever looks into one. The activity log has one line for each |
| `secret_key` | The key that signs login sessions |
| `installation` | This installation's own identifier, so that two installations never mix their backups in one location, nor their cookies in one browser |
| `setup` | The word that ends a new installation's setup link. There until the first admin account has been made, or restored with a backup |
| `running.json`, `running.lock` | There while the server runs (where it is listening, and its hold on the folder), and gone when it stops |
| `restoring` | There while a backup is being restored. Left behind only by a restore that was cut short (the server stopped under it): the log and Settings → Backups then say which backup to restore again |
| `uploads/` | Files on their way in or out: an upload in progress, a map file being previewed. Cleared daily |
| `cache/` | Copies of pictures, made for showing: a model's picture cut to the product in it, and the pictures in Downloads, smaller. Made again when they are needed, so it is in no backup and safe to delete |
| `start/` | Optional: catalog and map files to import on the first run |
| `README.txt` | What is in the folder, in short, for whoever opens it. Written at every start |

> [!NOTE]
> The data folder is readable only by the account that runs Geneseeer (its permissions are set at every start): it
> holds password hashes, login sessions and photos.

If `hosting.json` cannot be read (a slip in a text editor, say), the server does not fall back to default settings: it
keeps the settings it was using, but no file is public by its collection's default and no old backup is deleted, and
says so in the log, in `./geneseeer status` and on Settings → Server, where saving the settings puts the file right.

To move the data folder to another server, see [Moving to another server](server.md#moving-to-another-server).

---

**Previous:** [Documentation](README.md) · **Next:** [Running it on a server](server.md)
