[Geneseeer](../README.md) › [Documentation](README.md) › Backups and restore

# Backups and restore

A backup is the whole setup in one folder, or in one `.zip` file once downloaded: it is how a copy goes back to an
earlier day, and how it moves to another server.

**On this page**

- [How backups are taken](#how-backups-are-taken)
- [The Backups page](#the-backups-page)
- [What a backup holds](#what-a-backup-holds)
- [Locations](#locations)
- [Verified](#verified)
- [Restore](#restore)
- [On the server](#on-the-server)
- [Downloading and uploading](#downloading-and-uploading)
- [Seals](#seals)
- [Keeping backups private](#keeping-backups-private)

## How backups are taken

Backups are created automatically while the server runs, on the **Schedule** set on Settings → Backups: every hour
(at the top of it), or every day, week or month at a time of day (every week on a day of the week, every month on a
day from the 1st to the 28th, or its last day). By default, every day at 2:00 AM. One missed while the server was
stopped is taken as soon as it starts again. A backup is taken only when something has changed since the newest one
(logging in does not count): where nothing has, that one still holds the data as it stands, and Settings → Backups
says so ("Nothing has changed since"), as Settings → Server does under **Health**. If the schedule has asked twice
since the data was last backed up, scheduled backups are failing: Settings → Backups says so, and why, Settings is
marked with **!** in every page's bar, and Settings → Server (under **Health**) and `./geneseeer status` say that
backups are overdue. An uploaded backup is no backup taken here: it never makes failing backups look fine. One
dated ahead (taken while the server's clock was wrong) is passed over: the schedule takes one now, dated right.

```mermaid
flowchart LR
    data[("Data folder")]
    kept[("backups/, and the<br>other locations")]
    zip["One .zip file"]
    other[("Another copy,<br>or a new one")]
    data -->|"on a schedule,<br>Back up now,<br>before a restore<br>or an update,<br>an import or<br>a building replaced"| kept
    kept -->|"Restore"| data
    kept -->|"Download, from<br>inside the network"| zip
    zip -->|"Upload, then its Restore,<br>or a new copy's<br>setup page:<br>up to 250 MB"| other
    zip -->|"./geneseeer restore FILE,<br>any size"| other
```

The kinds of backup, as the list on Settings → Backups names them:

| Type | Taken |
|:---|:---|
| Scheduled | While the server runs: by default every day at 2:00 AM, where something has changed |
| Manual | **Back up now** on Settings → Backups, or `./geneseeer backup` |
| Before restore | Before a restore |
| Before update | Before a new version brings the database up to date |
| Before replacing a building | Before a building is replaced from a map file, or put back from a backup |
| Before an import | Before an import of contacts that changes anyone already here, or the models list is put back from a backup |
| Uploaded | A backup file brought in: with **Upload** on Settings → Backups, on a new copy's setup page, or with `./geneseeer restore FILE` |

Backups thin out as they age, so that the history reaches far back without filling the disk:

| Kept | For |
|:---|:---|
| Every backup | 2 days |
| The one that shows how things stood at the start of each day | 2 weeks |
| ... of each week (from Sunday) | 2 months |
| ... of each month | As long as **History** says: 3 months, 6 months, 1 year (the default), 2 years, 5 years, or for good |
| One taken manually or before a change (a restore, an update, a building replaced, an import) | A month at least, from when it was last asked for |
| One uploaded | A month from its upload |
| One marked **Keep** | Until it is deleted |
| One whose `backup.json` cannot be read | Until it is deleted (it is reported as damaged) |

A backup that stood for several days while nothing changed shows how things stood at the start of each of them, and
is kept for the last. Which one shows a day is decided by nothing but when the backups were taken, so a schedule
changed later changes nothing of it. The newest backup is never removed, and nothing is removed while backups are
failing (what is kept is then how things stood before). Thinning is done right after a backup is taken, so a new
one is always there first.

A file deleted from Downloads, or replaced by a new one, stays in the backups that hold it for as long as **Deleted
files** says: 7, 30 (the default) or 90 days, 1 year, or the whole history. It counts from the first backup taken without
it. Then it is taken out of every backup, which frees the room it took (a large installer kept in a year of backups
takes its room for a year). A backup that held it says so in its `marks.json`, and a restore from it goes without
that file and says which it was: the file is not listed with nothing behind it. Backups uploaded from elsewhere keep
what they hold. It also goes sooner, with the last backup holding it, as the backups thin out: how long each one deleted
is kept, on the Backups page, is whichever comes first. With neither Downloads nor Device and model files in
**Contents**, backups hold no files, and Deleted files says **Not kept**.

**Back up now**, and the backup taken before a restore, a building replaced or an import, takes no second copy of what
the newest backup already holds: where nothing has changed since it, that one is kept as the way back, and a scheduled
one is marked with the type asked for (Manual, Before restore…), so that it is listed and kept as one. Back up now says
which it was, and that backup is kept a month from then. The backup before an update is always taken. A newest backup
that does not hold everything the new one would (pictures left out of it, say, or its map files and models list), that
the last verification found damaged, or that is no longer as this server made it, is never taken for the new one.

## The Backups page

Settings → Backups says first how the backups stand, then lists them:

- **Last backup**: when it was taken, and what has changed since ("Changed since: 2 buildings, 1 model"), or that
  nothing has. **Verified**: how many backups the last verification read back as they were written, and when.
  **Storage**: the room the backups take on this server (a file several backups share is counted once, and the
  pictures and files in use not at all), with the deleted files' share and the room left.
- Above them, what needs attention, with what to do about it: scheduled backups failing (and why), a backup damaged
  (**Repair**), and a location unreachable or one that could not take every backup (full, say). While any of these lasts, Settings is marked with **!** in every page's bar, and Backups in Settings' panel.
- The list: when each backup was taken, its type and what changed since the backup before it, newest first (the
  newest 12, then **Show all**). **Back up now** takes one; **Upload** adds one from a file (see
  [Downloading and uploading](#downloading-and-uploading)). A backup is downloaded with Edit on or off; **Restore** and
  **Delete** stand beside **Download** with Edit on. Restore asks first, with your password, and there a backup this
  server sealed, and that holds its settings (**Contents**), has a box to check: **Also restore its server settings**.
- Then the backup settings (**Schedule**, **History**, **Deleted files**, **Contents**, **Locations**), and the files
  deleted from Downloads that the backups still hold: where each was, when it was deleted, and how long it is kept.
  **Put back** puts one back where it was, as the newest backup holding it had it: its name, notes, tags and link,
  in its folder (made again, as it was, if it was deleted too), with a number added to its name if another file there
  has it now. A file of a device, a model, a person or a building that is gone since says so, and stays in the
  backups. A file of a login renamed since goes back to it. With Edit on, **Remove** takes one out of every backup at
  once, with your password.

A backup's date opens its own page, with the backups before and after it a click away:

- **Changed since**: what is different now ("2 buildings, 1 model"), which a restore brings back as it was. **Kept
  until**: when thinning out would remove it, and why it is kept that long. **Verified**: whether its copy in every
  location reads as it was written.
- **Changed since this backup**: each building that is different now, added since or gone from the map, with its map
  file as it was then (**Map file**: one building, to look at or to bring back as a map file is), and the models list
  as it was then, as a catalog file (**Catalog file**). The buildings that are the same as now are listed under a fold.
  A backup that did not record what it holds says so, and restores only as a whole.
- With Edit on, **Put back** beside a building puts that building back as it was then, with your password: its
  floors, rooms, devices and wiring take the place of those it has now (as **Replace** on Settings → Buildings does:
  it keeps its name now, its files in Downloads, its managers and **Hidden**), or, gone from the map, it is added
  again under the name it had (and, where nothing has been restored since the backup was taken, its own id, so that
  links to it open it again). The photos, floor plans and device files it names that are no longer here come back from
  the backup with it, each checked against what the backup recorded of it, the device files with who their links let
  in; the people and models it names that are gone come back too, the models as they were. Nothing else changes:
  someone based in another building now stays there, and a link from another building into a port it did not have then
  is let go (and said). How things stood is backed up first (**Before replacing a building**, with the building's name
  as its note), so a put back can be undone too. A backup taken before a restore knows the buildings by their names:
  the restore gave out again the ids given out after the backup it restored, to other things.
- With Edit on, **Put back** beside the models list (where a model of then is gone or different now) brings back the
  models of then that are gone or different now,
  with your password: those deleted are added again, with their pictures and supplies, and those changed get back
  their maker, name, type, notes, links, picture and supplies. No model is deleted, and one added since stays. All of
  it is put back, or none of it. How things stood is backed up first (**Before an import**, noted "Models list").
- A part of a backup that does not read as it was written (a map file, the models list) is not put back: the page
  says so and offers **Repair**. A backup this server did not seal says so before anything is put back from it.
- **Keep** holds the backup until it is deleted (press again to let it thin out with the others), with Edit on or off.
  With Edit on, a note can be typed beside its type, up to 80 characters, and saved with the page's **Save**.

## What a backup holds

- A backup is a folder with the same layout as the data folder. It always contains the database, each building as a
  map file and the models list. The rest are optional (**Contents**, on Settings → Backups), and all held by default,
  so that one backup is the whole setup: **Pictures** (tracing images, model pictures and photos), **Device and model
  files** (configurations, manuals and firmware kept with devices and models), **Downloads** (the files in General,
  Buildings and Users), **Settings** (`hosting.json`) and the **Activity log** (with the downloads log). Copying a
  backup's contents into a new installation's empty data folder restores that setup.
- A backup taken before a restore, before a building is replaced from a map file or before contacts are imported is
  the way back from that. Whatever is selected, it holds the pictures and every file (before a restore, the settings
  too) in the data folder, where they take no extra space; other locations get it with the selected contents only.
- Pictures and files that have not changed are shared between consecutive backups rather than copied again, where the
  location's file system allows it (hard links). On the few that do not (some network shares), every backup holds a
  full copy of them, and the activity log says so. The logs are copied into every backup that holds them: about 10 MB
  at most (the activity log's three files of up to 2 MB, the downloads log's two), so the 30 to 40 backups that daily
  backups and a year of History keep take up to about 400 MB for them.

## Locations

Backups can be stored in any number of **locations**, such as another disk or a mounted network share (**Add
location**, Edit on or not, with the admin's password). A location that is unreachable is skipped and brought up to
date at the next backup, and is reported on Settings → Backups, under **Health** on Settings → Server and by
`./geneseeer status` for as long as it is. One that cannot take a backup (full, say) is still thinned out as its
backups' time comes, which may make room; it is given the rest at every backup, and Settings → Backups says why it is
behind until it has them all. A location holds the backups of one installation: a folder already used by another is refused. A server
rebuilt from a backup's contents is a new installation, so the locations in its settings show as unreachable: remove
them and add a new folder (the old one stays as it is, and `./geneseeer restore FOLDER` restores from it).

## Verified

A backup is listed only once it has been written whole and read back: its database passes SQLite's own check and
reads as it was written (its SHA-256 is in its `backup.json`), as do its map files, models list and contents. A copy
in another location is read back the same way. Every night, between 2 and 6 AM (or at any hour, on a server that has
not been running at night for two days), every backup in every location is read again, with every picture and file
it holds, and compared with the SHA-256 recorded for each, so that damage is found before the backup is needed. A
file shared by many backups is read once. What is found wrong is said in the activity log, kept in
`backups/checked.json`, and said on Settings → Backups (a backup's own page says which part, and in which location).
**Repair** puts each damaged part right from a sound copy of it: the same backup's in another location, or the picture
or file in use where it still reads as recorded. A map file, the models list or the contents with no sound copy anywhere
is made again from the backup's own database, and used where it reads as recorded. A file several backups shared is written once and shared again.

## Restore

A restore brings back everything as the backup holds it. To bring back one building, the models list or a deleted
file and leave the rest as it is, use **Put back** instead (see [The Backups page](#the-backups-page)).

| | Restored |
|:---|:---|
| The database, and any pictures and files missing here | Always |
| The place's settings: its name, logo and colors (Appearance), the settings on Settings → Users & permissions (email logins, file access, admin upload limits, login limits, session length) and the time zone | With every restore of a backup that holds settings (held by default; a bare `db.sqlite3` holds none) |
| This server's settings: port, extra names, address for links, HTTPS, update address | Only with **Also restore its server settings** (`--with-settings`), and never what would cut off how this server is reached now |
| **Listen on** and **Proxy address** | Never |
| How backups are kept: how often, for how long, what they hold, where | Never |
| The activity log | Only onto a server that has no admin account yet |

**Restore** replaces the database, adds any missing pictures and files, and brings the settings that belong to the place
with its data: its name, logo and colors (Appearance), the settings on Settings → Users & permissions (email logins,
file access, admin upload limits, login limits, session length) and the time zone. The settings that belong to this server (port, extra
names, address for links, HTTPS, update address) stay as they are unless **Also restore its server settings** is checked
(`--with-settings` on the command line), and even then nothing is taken that would cut off how this server is reached
now: a port it cannot listen on and a certificate it cannot load stay as they are, and the extra names it answers to are
kept beside the backup's. **Listen on** and **Proxy address**, which decide who can reach the server and whose word it
takes about each visitor, are never restored (an empty proxy address is a proxy on this server, not none). The restore
says which were kept, and why.

How backups are kept (how often, for how long, what they hold, where) is never restored: restored, a shorter history
would delete backups taken since. Nor is the activity log: the one here goes on, with the restore in it, and the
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

### Backups from an earlier version

Backups made by a version before 1.3 stay in the backups folder as they are, but this version leaves them alone: they
are not listed, thinned out, verified or restored here. The Backups page counts them, and with Edit on, **Delete them**
removes them all (with your password) once you no longer need them. To restore one, go back to the version that made
it ([Rolling back](updates.md#rolling-back)) and restore it there with `./geneseeer restore NAME`. The older version
keeps its own number of scheduled backups (30 unless set otherwise there) and removes the oldest beyond it, 1.3's
included, each time it takes or restores one: download or copy aside first any scheduled backup you want to keep.
Backups taken by hand, uploaded, or taken before a restore it keeps.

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
network only among them (from outside, the button is grayed out and says so). It asks first what goes in the file:
the database, the buildings' map files and the models list always, and each of the other parts the backup holds
unless its box is unchecked (Pictures, say, to send a small file), with the file's size as chosen. The file restores
this server, or starts a new one, whatever was left out.

**Upload** (in the list's bar) adds such a file, or a bare `db.sqlite3`, up to 250 MB, as an uploaded backup: it is
listed and verified like the others, its own page says what is different from now, and its **Restore** puts it in
place. For a larger file, copy it to the server and run `./geneseeer restore FILE`. A new installation's setup page
restores one at once, in place of creating its first admin account (see [First run](install.md#first-run)).

Downloading a whole backup, restoring and deleting one, and removing a deleted file from the backups ask for the admin's
password. A building's map file and the models list from a backup's own page ask for none, and can be downloaded from
outside the network too: they hold no accounts and no files, as a building's **Export** does not.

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
