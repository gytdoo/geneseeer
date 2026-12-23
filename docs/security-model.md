[Geneseeer](../README.md) › [Documentation](README.md) › Security model

# Security model

What the program does to protect a copy: who is given what, how files and their links are kept, what passwords and
requests are held to, and what is written down.

> [!NOTE]
> To report a security problem, see [SECURITY.md](../SECURITY.md): privately, never in an issue.

HTTPS, the certificate and reverse proxies are set out in [Running it on a server](server.md#https).

**On this page**

- [Logins and what they are given](#logins-and-what-they-are-given)
- [Files by their links](#files-by-their-links)
- [The setup link](#the-setup-link)
- [Changes and the admin's password](#changes-and-the-admins-password)
- [Passwords](#passwords)
- [Signed updates](#signed-updates)
- [What each login is sent](#what-each-login-is-sent)
- [Failed logins](#failed-logins)
- [Request limits](#request-limits)
- [What pages may do](#what-pages-may-do)
- [Files opened and looked at](#files-opened-and-looked-at)
- [Pictures and files brought in](#pictures-and-files-brought-in)
- [The activity log](#the-activity-log)
- [Cookies](#cookies)
- [The data folder and the service](#the-data-folder-and-the-service)

## Logins and what they are given

Every page and all data require a login, but for a file whose access lets anyone with its link in (Downloads,
[**Links and access**](downloads.md#links-and-access)): that file, or that folder's page of what it shares, by its
exact address; and, where guests are let in and given Downloads, a page of Downloads a guest has
([Guests](downloads.md#guests)), as a guest. Nothing else. This includes pictures: a tracing image is served only to logins that can see its
building, a person's photo only to logins that can open People and are shown that person (and to the person's own
login), and a reference photo only to logins given photos that can see the room, device or wall jack it is of. A file
in Downloads is served only to a login given that kind of file (for a device's own, one that can see the device; for a
person's own, that person and the admins); anyone else is told there is no such file.

## Files by their links

Someone not logged in is given a file only by its exact address, and only one that is public or has a password (in the
network only, from inside it), and a folder's bare page only where it, or a folder over it, is made so: listing
nothing that would not let them in, with no count of it, and of what is over the folder only the folder it is in,
where its own page lets them in too. Anything else under `/downloads/` (a file or a folder of any other access, a
page, an address of nothing) sends them to the login page with the same answer, and asks the database the same
questions, whatever is there, so that nothing tells them what is kept.

Where an admin has turned guest access on and given guests Downloads, what is public is listed to anyone, and no
longer reached by its link alone: the address of a page of Downloads that a guest has lets someone not logged in into
it as the guest ([Guests](downloads.md#guests)). The guest is whoever asks to be one, so it has the folders that are
public all the way up and the files there that are public or ask a password of their own, never what is for people
signed in, and from outside the network nothing kept in it. What a guest has at an address is asked before anyone is
let in, with nothing written; a file or a folder that is not a guest's ends the way to it where a missing one would,
so an address with nothing for a guest still gets the same answer and asks the same questions as an address of
nothing, for someone not logged in and for a guest alike. Only a page that is asked for (a GET) lets anyone in, and a
file's own address never does.

In the network only holds for everyone, logins and admins too, and is let go of only from inside the network. A
password, a file's or a folder's, is kept hashed, asked of everyone, and its wrong tries are counted for the address
they come from, all files together (120 as a copy starts, and its /64 four times that), and slowed for the file from
everyone together, a minute at most between tries (see [A file's password](downloads.md#a-files-password)).

Inside the network is a private address (10.x, 172.16–31.x, 192.168.x, fc00::/7), a link-local one, or the machine
itself (a public address never is, whatever network the machine is on), by the address a request is believed to come
from: behind a reverse proxy only the word of the one entered on Settings → Server, and a visitor it passed on without
saying whose address it is, or one that came with a proxy's headers from anywhere else, is outside. A proxy that sends
no forwarding headers at all makes every visitor look like the machine itself, inside.

Nothing is for search engines: `/robots.txt` turns every crawler away, and every answer says `noindex, nofollow`.

## The setup link

A new installation has no accounts and no default password. Its first admin is created with the setup link, or comes
with a backup restored there: a long random address, kept in the data folder (readable only by the account that runs
the server) and shown where the server was started. It works only while there is no admin; after that, like any wrong
address, it answers as a page that does not exist.

## Changes and the admin's password

Changes require permission to make them (Edit, or Manage for files, in that part of the app), checked on the server
for every request; Settings requires an admin (or a login given Settings). A login changes only what it is shown: a
building, room, device, cart, file or detail it cannot see is not changed through anything it can, and a save leaves
it as it was. Changes to who can get in or what a login may do (accounts, permissions, email logins and their
passwords, guest access, and login security: the failed logins allowed, the lockout time and the session length),
restoring, downloading whole or deleting a backup, putting part of one back, removing a deleted file from the
backups, adding a backup location, changing where updates come from and installing one also require that admin's
password, asked for as they are saved.

## Passwords

Passwords are kept hashed and cannot be read back, and the app makes none: everyone chooses their own (an email login,
as they set up their account). **Set up your account** says whether an address is in People, so its tries are counted
for the address they come from, as failed logins are, and each address it takes is a line of the activity log; it
shows nothing People has for an address (no name, phone number or photo) before its password is chosen; it takes a
photo (up to 32 MB) only once an address that may be set up has been entered, and the address it set up is checked
again as it saves.

With **New accounts wait for approval** on, an account it sets up lets nobody in (no session, page, API or file link
that needs a login) until an admin approves it, and nothing its person entered reaches People before then. Only its
right password is told that it waits; to anyone else, a waiting address is answered as one set up.

## Signed updates

An update is installed only if it is signed by the program's publisher (see [Updates](updates.md)); where it was
fetched from does not make it trusted.

## What each login is sent

What each login is sent about a device, a wall jack or a room is one table in `inventory/access.py`, by the permission
that shows it. Anything not listed there goes to admins only, and a test fails until a new field is listed. The same
table says what a login may write: what it is not shown, it cannot change.

## Failed logins

| After, as a copy starts | What is held back |
|:---|:---|
| 8 failed logins for a username from one address | That username, from that address, for ten minutes |
| Five times as many (40) from one address, across all usernames | That address |
| Twenty times as many (160) from one IPv6 network, its /64 | That network |
| Twice as many (16) within an hour for a username, from all addresses together | That username, paused for an hour in every browser that has not logged in with it |

After eight failed logins, further attempts for that username from that address are blocked for ten minutes; an
address is also blocked after five times as many failures across all usernames, and an IPv6 network (its /64, one
home's or one school's) after twenty times as many. Past twice as many failures for a username from all addresses
together (16 within an hour, as a copy starts), it is paused for an hour in every browser that has not logged in with
it. Both values are configurable in Settings → Users & permissions.

A browser that has logged in before is counted on its own instead, whatever its address, so that others' failures
where it is cannot lock its user out. Coming in as the guest is counted the same way (by the login page's button and
by the address of a page of Downloads, together: ten times a login's attempts, 80, from one address within the lockout
time), and so is an address typed at Set up your account that cannot be set up there. The addresses it takes are
counted apart, with room for a whole staff setting up their accounts at once behind one router (25 times a login's
attempts: 200, each given back as its account is set up); past that it is busy, and says to try again in a moment.

## Request limits

| What | Its limit |
|:---|:---|
| A request from a login that can change nothing | 1 MB, refused before it is read (its own profile photo aside: up to 32 MB) |
| A file | The login's own **Max file size** and **Storage quota** |
| Anything else | 260 MB |
| The disk | Nothing is taken in that would leave less than 256 MB free |
| A body sent in pieces (chunked), its size not said beforehand | Refused, from everyone |
| A request's head | It must arrive within 15 seconds |
| What a request sends with it | Within 15 seconds more, and a second for every 16 KB of it; an upload from a login that may send it takes as long as it takes, once the server has accepted it |
| Connections at a time | 128, of which at most 48 send files and 48 play a video or a recording; past that, a download is answered 503 |
| A browser that stops taking a file | Waited for up to five minutes, then the file is cut |
| Someone not logged in | Nothing larger than a form, but a photo as they set up their account (twelve at a time from one address) and a backup to a new installation's setup link (up to 250 MB) |

Only an account that can change something can send the server anything large: from anyone else, a request of more than
1 MB is refused before it is read. Files come only from a login that manages that kind of file, and each only as large
as that login's own limits (Max file size, Storage quota: a request larger than what is left of its room is refused
before it is read); nothing else more than 260 MB; and nothing is taken in that would leave less than 256 MB free on
the disk. A large body that is refused is not read on: whoever sent it is told at once (behind nginx, only once nginx
has received all of it). A body sent in pieces (chunked), its size not said beforehand, is refused from everyone.

Connections that say nothing, or that send a body nobody asked for, cannot tie up the server. A request's head must
arrive within 15 seconds, and what it sends with it within 15 seconds more and a second for every 16 KB of it (a 900
KB photo from a phone on a poor line, 40 KB a second, gets through), or it is answered 408 and the connection closed.
Only an upload from a login that may send it takes as long as it takes, once the server has accepted it; someone not
logged in sends nothing larger than a form but a photo as they set up their account (twelve at a time from one
address) and a backup to a new installation's setup link while the link works (up to 250 MB), and each keeps to its
time.

The server answers 128 connections at a time, and at most 48 of them send files (and 48 a part of a video or a
recording, as it plays): past that, a download is answered
503, "busy sending files, try again in a moment", so that a class fetching one large file, or anyone fetching it over
and over, never leaves the rest unanswered or slows their pages much. A browser that stops taking a file (a download,
a backup, a list) is waited for up to five minutes, a download keeping its place; past that the file is cut. A file of
Downloads can be taken up again where it stopped, by the file's mark, so that no part of another file is joined to it;
a backup, the logs or a list start over.

> [!IMPORTANT]
> What this cannot stop is someone who keeps 128 slow connections open, opening each again as it is closed: everyone
> else then waits, up to a minute and a half a page (a form of 1 MB is given that long), and longer if they come from
> many addresses, each with twelve photos for Set up your account. Where that matters, put nginx in front (see
> [Behind nginx](server.md#behind-nginx)): it holds slow senders itself, and passes each request on whole. Caddy
> passes them on as they arrive.

## What pages may do

A Content-Security-Policy allows scripts, fonts and connections only from the app itself, images only from the app or
made in the page, and no plugins; styles come from the app, plus the inline styles the map library positions things
with. Pages cannot be framed by other sites and are not stored by shared caches.

Entered text is always displayed as text and never executed, on the map, in Settings and in exports.

## Files opened and looked at

A file's name decides how it is sent, and nothing in the file does. A PDF, a picture, a video, a recording or a .txt file
is sent as that one type, for the browser to open; everything else is sent to be saved (`Content-Disposition:
attachment`, `application/octet-stream`). A web page (.html) or a drawing (.svg) is always saved: opened at the app's own
address, it would be a page of the app's. Every file goes with `nosniff` and a Content-Security-Policy of its own that
lets it run nothing and load nothing from anywhere else, and the browser is told to keep none of it.

A [preview](downloads.md#previews) is asked for at the file's own address and passes every check its download does: who
its access lets in, the network, the password. Nothing in an uploaded file is trusted, and none is given more time or
memory than was set beforehand:

| The file | What is done with it |
|:---|:---|
| A picture | Never in a page as it came: the server makes a copy of the picture alone, without whatever else its file carries, one at a time, and shows that. One over 64 MB or 50 million pixels is not opened, and one whose opening has brought the server down twice is not opened again |
| Text, a sheet | The first 128 KB, always as text, whatever it says. Characters that draw nothing are shown as signs, and those that turn the direction of the letters after them are left out |
| A .zip | Its own list of names is read, up to 1 MB of it. Nothing is unpacked, so a zip made to fill a disk is a list of names |
| A PDF | Shown by the browser's own viewer, walled off from the page it stands in |
| A video, a recording | Played by the browser from the file, a part at a time |

The text of a device's or a model's file, or of any file that holds a private key, is sent only once **Show contents** is
pressed. A picture's copies are kept by the browser for a day, but never those of a file that has a password, is for admins
only or is kept in the network; nor is the page such a file is looked at on.

## Pictures and files brought in

Uploaded pictures are verified to be images (PNG, JPEG, WebP or GIF) and re-encoded, which also removes embedded
location data. Files brought in from elsewhere (map files, catalog files, backups) are checked before anything is
changed.

Passwords are stored hashed and cannot be read back. Backups contain no login sessions.

## The activity log

The activity log records logins, failed logins, changes with who made them (moving things about on the map is not
noted move by move), and lists taken away as exports; files downloaded or looked at go to a log of their own beside it
(downloads.log, read with it on Settings → Activity), so that anyone taking a public file over and over, or anyone as
the guest, never pushes out the rest; the same file taken by the same login, or from the same address, is one line in
ten minutes, the next saying how many more.

What anyone can cause in the activity log itself without logging in (failed logins, the guest coming in and leaving, a
file's wrong passwords) is written up to 60 lines a minute and 300 an hour of each kind, the rest of that minute or
hour said in one line, so that a flood of one kind hides nothing of another, and one that never stops takes a week to
push the rest out; which login name is paused, and which file's password slowed, are always written.

The guest coming in from one network is one line in ten minutes, as downloads are. Routine refusals (a page that does
not exist, an expired login) are left out, and a problem that keeps repeating is written once and then not again for
ten minutes, so the log is not filled by someone knocking.

## Cookies

Every cookie is named for its installation (a few characters worked out from its `installation` file), so that two
installations on one machine, whose cookies a browser keeps together, never read or replace each other's: logging into
one, switching Edit, choosing a theme or opening a floor there leaves the other as it was.

## The data folder and the service

The data folder is private to the account that runs the server, and the systemd unit printed by `./geneseeer service`
confines the service to what it needs.

---

**Previous:** [Maintenance](maintenance.md) · **Next:** [Development](development.md)
