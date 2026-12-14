[Geneseeer](../README.md) › [Documentation](README.md) › Backups and restore

# Backups and restore

A backup is the whole setup in one folder, or in one `.zip` file once downloaded: it is how a copy goes back to an
earlier day, and how it moves to another server.

**On this page**

- [How backups are taken](#how-backups-are-taken)
- [What a backup holds](#what-a-backup-holds)
- [Locations](#locations)
- [Restore](#restore)
- [On the server](#on-the-server)
- [Downloading and uploading](#downloading-and-uploading)
- [Seals](#seals)
- [Keeping backups private](#keeping-backups-private)

## How backups are taken

Backups are created automatically while the server runs: by default every 24 hours, keeping the newest 30. Nothing is
backed up while the server is stopped. If the newest backup is older than twice the interval, Settings → Server (under
**Health**) and `./geneseeer status` say that backups are overdue, and the log says why.

```mermaid
flowchart LR
    data[("Data folder")]
    kept[("backups/, and the<br>other locations")]
    zip["One .zip file"]
    other[("Another copy,<br>or a new one")]
    data -->|"on a schedule,<br>Back up now,<br>before a restore<br>or an update,<br>an import or<br>a building replaced"| kept
    kept -->|"Restore"| data
    kept -->|"Download, from<br>inside the network"| zip
    zip -->|"Upload and restore,<br>or a new copy's<br>setup page:<br>up to 250 MB"| other
    zip -->|"./geneseeer restore FILE,<br>any size"| other
```

The kinds of backup, as the list on Settings → Backups names them:

| Type | Taken |
|:---|:---|
| Scheduled | While the server runs: by default every 24 hours, the newest 30 kept |
| Manual | **Back up now** on Settings → Backups, or `./geneseeer backup` |
| Before restore | Before a restore |
| Before update | Before a new version brings the database up to date |
| Before replacing a building | Before a building is replaced from a map file |
| Before an import | Before an import of contacts that changes anyone already here |
| Uploaded | A backup file brought in to be restored: with **Upload and restore**, on a new copy's setup page, or with `./geneseeer restore FILE` |

The list shows each backup's type (scheduled, manual, before restore, before update, before replacing a building,
before an import, or uploaded), contents and locations. Only scheduled backups are thinned out automatically; the
others stay until deleted. A backup is downloaded with Edit on or off; **Restore** and **Delete** stand beside
**Download** with Edit on, and **Upload and restore** under the settings. Restore asks first, with your password, and
there a backup this server sealed has a box to tick: **Also restore its server settings**.

## What a backup holds

- A backup is a folder with the same layout as the data folder. It always contains the database; pictures and files
  (Downloads), the settings (`hosting.json`) and the activity log (with the downloads log) are optional (Settings →
  Backups), and held by default, so that one backup is the whole setup. Copying a backup's contents into a new
  installation's empty data folder restores that setup.
- A backup taken before a restore, before a building is replaced from a map file or before contacts are imported is
  the way back from that. Whatever is selected, it holds the pictures and files (before a restore, the settings too)
  in the data folder, where they take no extra space; other locations get it with the selected contents only.
- Pictures and files that have not changed are shared between consecutive backups rather than copied again, where the
  location's file system allows it (hard links). On the few that do not (some network shares), every backup holds a
  full copy of them, and the activity log says so. The logs are copied into every backup that holds them: about 10 MB
  at most (the activity log's three files of up to 2 MB, the downloads log's two), so the 30 scheduled backups kept by
  default take up to about 300 MB for them.

## Locations

Backups can be stored in any number of **locations**, such as another disk or a mounted network share (**Add
location**, Edit on or not, with the admin's password). A location that is unreachable is skipped and brought up to
date at the next backup, and is reported under **Health** on Settings → Server and by `./geneseeer status` for as long
as it is. A location holds the backups of one installation: a folder already used by another is refused. A server
rebuilt from a backup's contents is a new installation, so the locations in its settings show as unreachable: remove
them and add a new folder (the old one stays as it is, and `./geneseeer restore FOLDER` restores from it).

## Restore

| | Restored |
|:---|:---|
| The database, and any pictures and files missing here | Always |
| The place's settings: its name, logo and colors (Appearance), Settings → Users' settings (email logins, file access, login limits, session length) and the time zone | With every restore of a backup that holds settings (held by default; a bare `db.sqlite3` holds none) |
| This server's settings: port, extra names, address for links, HTTPS, update address | Only with **Also restore its server settings** (`--with-settings`), and never what would cut off how this server is reached now |
| **Listen on** and **Proxy address** | Never |
| How backups are kept: how often, how many, what they hold, where | Never |
| The activity log | Only onto a server that has no admin account yet |

**Restore** replaces the database, adds any missing pictures and files, and brings the settings that belong to the
place with its data: its name, logo and colors (Appearance), Settings → Users' settings (email logins, file access,
login limits, session length) and the time zone. The settings that belong to this server (port, extra names, address
for links, HTTPS, update address) stay as they are unless **Also restore its server settings** is ticked
(`--with-settings` on the command line), and even then nothing is taken that would cut off how this server is reached
now: a port it cannot listen on and a certificate it cannot load stay as they are, and the extra names it answers to
are kept beside the backup's. **Listen on** and **Proxy address**, which decide who can reach the server and whose word
it takes about each visitor, are never restored (an empty proxy address is a proxy on this server, not none). The
restore says which were kept, and why.

How backups are kept (how often, how many, what they hold, where) is never restored: put back, a smaller number kept
would delete the backups taken since. Nor is the activity log: the one here goes on, with the restore in it, and the
backup keeps its own, so that restoring an old backup cannot erase the record of what was done since; but onto a
server that has no admin account yet (a new one: from its setup page, or with `./geneseeer restore`), a backup brings
its activity log, with the new server's own lines, the restore's among them, after it.

### Checked first

A database holding triggers, views or virtual tables, which no Geneseeer database has, is refused, and so is a backup
from a newer version. Everything is checked before anything is changed, and the current data is backed up first,
settings included, so a restore can be undone. If that backup cannot be taken (no room on the disk, as a rule), the
restore is refused and nothing changes. Only data that cannot be read at all is restored over without one: that
database is set aside in the data folder as `db.sqlite3.damaged-DATE`, never written over, and the restore says so.

### Logging in after a restore

A restore logs everyone out. The admin who asked for it stays logged in where the backup has their account with the
same password (a backup of this same installation, as a rule); otherwise they are logged out too, the login page says
so, and they log in with an account from the backup.

## On the server

**On the server,** a restore is made with the server stopped. As the system service: `./geneseeer stop`,
`./geneseeer restore FILE`, then `sudo systemctl start geneseeer` (plain `./geneseeer` there starts nothing, and says
so). Every time zone is known by name, older names such as US/Central too, whatever the system has; one that is not is
kept as this server's, and the restore says to choose one on Settings → Server.

```sh
./geneseeer stop
./geneseeer restore FILE
sudo systemctl start geneseeer
```

## Downloading and uploading

**Download** provides a backup as one `.zip` file, from inside the network only: it holds every file, those in the
network only among them (from outside, the button is grayed out and says so). **Upload and restore** takes such a
file, or a bare `db.sqlite3`, up to 250 MB; for a larger one, copy it to the server and run
`./geneseeer restore FILE`. A new installation's setup page restores one the same way, in place of creating its first
admin account (see [First run](install.md#first-run)). Downloading, restoring, uploading and deleting a backup ask for
the admin's password.

## Seals

Every backup is sealed with the server's secret key (an HMAC over its name, its description, its database and its
settings). A backup in another location that lacks a valid seal (planted there, changed since, or made by another
server) is marked **Not sealed**, its restore says so first, and its server settings are never restored from the page.
A restore puts back a file in Downloads only if its contents match the SHA-256 the restored database recorded for it.

## Keeping backups private

> [!CAUTION]
> A backup holds the accounts (with hashed passwords) but not the login sessions, and never the secret key, so a
> backup file cannot be used to get in as anyone. It is still sensitive: keep backup locations private.

---

**Previous:** [Map files and catalog files](map-and-catalog-files.md) · **Next:** [Updates and signing](updates.md)
