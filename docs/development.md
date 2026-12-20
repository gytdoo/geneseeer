[Geneseeer](../README.md) › [Documentation](README.md) › Development

# Development

How the source is run and tested, how the binary is built, and where each part of the program is. What is checked
before a release is in [`testing/README.md`](../testing/README.md), and how a release is made and posted on GitHub in
[`deploy/RELEASING.md`](../deploy/RELEASING.md).

**On this page**

- [Running and testing the source](#running-and-testing-the-source)
- [Building the binary](#building-the-binary)
- [Project layout](#project-layout)
- [License and third-party software](#license-and-third-party-software)

## Running and testing the source

```sh
./geneseeer dev        # development server on http://127.0.0.1:8000/, reloads when code changes
./geneseeer test       # run the automated tests
./geneseeer manage ... # any Django management command (makemigrations, shell)
```

The automated tests cover each part of the program; the build runs them with the libraries that go into the binary and
then walks the finished binary through its pages (`testing/walk.py`). What is checked by hand before a release, in a
real browser and with real binaries, is in [`testing/README.md`](../testing/README.md), with the scripts that do it.
`./geneseeer test update` runs one file of the tests (`testing/automated/test_update.py`).

## Building the binary

`deploy/build.sh` builds the binary that [Standalone binary](install.md#standalone-binary) describes.

About half of the file is Python itself. The rest is kept small by leaving out what the app never loads: the parts of
each library it does not use (other databases, Django's admin and development commands, charts and barcodes for PDFs,
picture formats that are not accepted) and anything only tests need. The list is in `deploy/geneseeer.spec`, with how
it was arrived at. `.build/venv/bin/python deploy/inside.py dist/geneseeer` shows what the file is made of.

The build is repeatable and checks its own work. Every library that goes into the binary is pinned in
`deploy/requirements.lock` at an exact version, with the SHA-256 of its file; the build installs from that list into a
fresh environment and refuses anything else. It then runs the automated tests with that same Python and those same
libraries. Finally it starts the finished binary on an empty data folder and walks through it (`testing/walk.py`),
starting where a new installation's first user does, at its setup link: its pages, each kind of change on the map, the
lists' exports, pictures and files uploaded, looked at and downloaded, map and catalog files, a backup taken,
downloaded, uploaded and restored, and a release signed by a key that is not the publisher's, refused. If any step
fails, or the walk leaves anything in the error log, nothing is called built; so a piece that was left out and turns
out to be needed stops the build rather than reaching a server.

`deploy/build.sh --relock` pins the newest releases that `requirements.txt` allows and builds with them, in the one
run; review the change to the lock file before the build is released. The build also writes `dist/SHA256SUMS`, so a
copy of the binary can be checked after it has been moved (`sha256sum -c SHA256SUMS`).

A release of a build is made with `deploy/release.py`: see [Publishing a release](updates.md#publishing-a-release) and
[`deploy/RELEASING.md`](../deploy/RELEASING.md).

## Project layout

<details>
<summary>Where each part of the program is, area by area</summary>

| Area | Files |
|:---|:---|
| Data model (rooms, devices, jacks, ports); geometry (areas, overlaps) | `inventory/models.py`, `inventory/geometry.py` |
| Map page and its JSON API | `inventory/map_page.py`, shared API helpers in `inventory/api.py` |
| Map page in the browser; its geometry; wheel, swipe and pinch | `inventory/static/inventory/map.js`, `geometry.js`, `gestures.js` |
| The design core: every value, every piece, the frame every page stands in, and how the pieces behave | `inventory/static/ui/tokens.css` (and `dark.css`: the same names by night), `core.css`, `frame.css`, `stack.js`, `ui.js` |
| The design reference (every piece in every state, at `/design/`) | `inventory/design_page.py`, `inventory/templates/inventory/design.html` |
| Search (the box in the bar at the top) | `inventory/search.py`, and in the browser `ui.js` |
| Wiring rules: switch and panel ports, jacks | `inventory/wiring.py` |
| Kinds of cable; cables that follow moved devices; auto-routing | `inventory/cables.py`, `inventory/autoroute.py` |
| Name, logo and colors of an installation | `inventory/appearance.py` |
| Inventory page | `inventory/inventory_page.py` |
| People page; room occupants | `inventory/people_page.py`, `inventory/people.py` |
| Model pages; catalog files | `inventory/models_page.py`, `inventory/catalog.py` |
| Excel, CSV and PDF exports | `inventory/exports.py` |
| People as contacts: vCard, Google and Outlook CSV out; contact lists read, previewed and imported | `inventory/contacts.py` |
| Map files; what a map file or a catalog file is exported by and imported through | `inventory/mapfile.py`, `inventory/mapfile_page.py` |
| Downloads: the page, a device's files from the map, taking files in and handing them out, who may have and change each place's files; each file's checksum, and the disk, as it arrives; files and folders carried onto a folder | `inventory/downloads_page.py`, `inventory/downloads.py`, `inventory/uploads.py`, and in the browser `files.js` |
| A file's preview, and the small pictures in lists: what each kind of file is shown as, how much of it is read, the copies of pictures | `inventory/previews.py`, `_preview.html`, `_filemark.html`, and in the browser `ui.js` |
| Downloads' addresses: each file's and folder's path, and what a path is read back as | `inventory/paths.py` |
| Public links: who a file's link lets in (its access, each collection's defaults), the mark that says it, a link opened by someone not logged in, a file's password, Share | `inventory/links.py` |
| The panel's stack on the pages beside the map (the choices at each level, the heading, the rows a level down) | `inventory/stack.py`, `_levels.html`, `_rows.html`, and in the browser `stack.js` |
| Shared page helpers: saving, sorting, paging of long lists, access checks, strict JSON | `inventory/pages.py`, and in the browser `ui.js` |
| Model picker | `inventory/static/inventory/picker.js` |
| Names asked for as they are wanted: rooms and people offered in a box, and a box that finds people and local accounts as it is typed | `inventory/static/inventory/names.js` |
| Picture conversion to WebP | `inventory/pictures.py` |
| Settings pages: Users & permissions, Buildings, Types, Appearance | `inventory/settings_page.py` |
| The permissions window, the same for every login and both shared roles: drawing it, reading what a Save sent of it, giving a login its role | `inventory/permissions.py`, `inventory/templates/inventory/_perms.html` |
| Settings pages: Server, Backups, Activity | `inventory/server_page.py`, `inventory/backups_page.py` (with `static/inventory/backups.js`), `inventory/activity_page.py` |
| Backups: taking, thinning, verifying, repairing, restoring; what each holds and what changed; putting back one part | `inventory/backups.py`, `inventory/backup_contents.py`, `inventory/put_back.py` |
| The `geneseeer` command; server settings file; web server and the app as it is handed to it; tray icon; updates, and whose signed releases they take; third-party licenses | `config/cli.py`, `config/hosting.py`, `config/web.py`, `config/wsgi.py`, `config/tray.py`, `config/update.py`, `config/signing.py`, `config/notices.py` |
| Icons and the built-in mark; template tags (icons, help blocks, sortable headings, linked chips, asset URLs, name and logo) | `inventory/icons.py`, `inventory/templatetags/assets.py` |
| What single pages add to the core; what is drawn on the map and floats over it | `inventory/static/inventory/pages.css`, `map.css` (the map library's own styles are brought into their layer by the map's page, `map.html`) |
| Permissions: what each part of the app takes, hidden buildings, what each login is sent and may write | `inventory/access.py` (a set of permissions: `Role` in `inventory/models.py`) |
| Login page, login throttling, choosing one's own password, security headers, request limits, activity log, picture access | `inventory/security.py` |
| Email logins: kept in step with People, who may log in, who may set up their account, their own address, a person's login, accounts waiting for approval | `inventory/logins.py` |
| Django settings (nothing to edit per server) | `config/settings.py` |
| Automated tests, one file per area | `testing/automated/` |

</details>

### The folders

- `config/` and `inventory/` are the program, and all of it: what the binary is made of.
- `deploy/` holds the script that builds the binary (`build.sh`), the lock file it is built from and what writes it
  (`requirements.lock`, `lock.py`), what the binary runs (`binary.py`), the list of what the binary leaves out
  (`geneseeer.spec`), a look inside a built binary (`inside.py`), the license texts of the libraries inside the Python
  the binary carries (`licenses/`), what makes a release of a build (`release.py`; see [Updates](updates.md)), how a
  release is posted on GitHub ([`RELEASING.md`](../deploy/RELEASING.md)), and the check every push to it goes through
  first (`prepush.py`).
- `testing/` holds everything that tests it: the automated tests (`automated/`), the walk through a running copy that
  the build ends with (`walk.py`) and the scripted visitor it walks as (`visitor.py`), the checks made in a real
  browser (`browser.py`, `crawl.py`, `behavior.py`, `maptools.py`, `accounts.py`, `smoothness.py`, `speed.py`, `update.py`), the
  service tried without installing it (`service.py`), a release tried on other Linux distributions in throwaway
  virtual machines (`distros.py`, `distros.sh`), GitHub's releases stood in for on this machine (`github_like.py`),
  and the list of what is run and when ([`README.md`](../testing/README.md)).
- `docs/` holds this manual, a file to a chapter with `README.md` its index, and the pictures it and the front page
  show: the screenshots, of the sample data and of a new copy's setup page; the logo, the program's mark as
  `inventory/icons.py` draws it; and `social-preview.png`, the picture a link to the repository is shown with (set on
  GitHub, in the repository's settings). The binary leaves it out.
- `.github/` holds the form an issue is reported with. [`SECURITY.md`](../SECURITY.md) says how to report a security
  problem, and [`CHANGELOG.md`](../CHANGELOG.md) what each release changed.
- `dist/` (not in git) is what the build makes: the binary and its checksum. `.build/` (not in git) is what it builds
  with, a Python of its own and the libraries; it can be deleted, and the next build fetches it again. `.venv/` is the
  Python the source runs and is tested with.
- Run from the source, the program keeps its data in `data/` (not in git), made when it is first needed.

Leaflet and Leaflet-Geoman are included in `inventory/static/inventory/vendor/`, with their licenses beside them.
There is no build step for the front end.

The interface's design core, and the conventions for adding to it, are in [Interface design](interface-design.md).

## License and third-party software

Geneseeer itself is under the MIT license ([`LICENSE`](../LICENSE)). It is built on Django, cheroot, WhiteNoise,
Pillow, openpyxl, ReportLab, jeepney, tzdata (Apache-2.0: the time zones), Leaflet and Leaflet-Geoman, and uses the EB
Garamond and DejaVu Sans typefaces (the second for the PDF exports, in `inventory/static/inventory/vendor/fonts/` with
its license); all of these are under permissive licenses of their own. `./geneseeer licenses` prints Geneseeer's
license and then the license of each, and Settings → Server links to the same text. The binary carries the licenses of
everything inside it: those libraries and what they bring with them (including the smaller libraries compiled into
Leaflet-Geoman's file), the loader that starts it, Python itself, and the libraries Python is built with (OpenSSL,
SQLite, zlib and the rest).

---

**Previous:** [Security model](security-model.md) · **Next:** [Interface design](interface-design.md)
