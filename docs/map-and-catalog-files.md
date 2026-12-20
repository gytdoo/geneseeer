[Geneseeer](../README.md) › [Documentation](README.md) › Map files and catalog files

# Map files and catalog files

Buildings and models are stored only in the data folder, never in the app or the binary, so a copy of the app contains
nothing about your organization. They move between installations as files, which an admin exports and imports where
the things themselves are listed:

| File | What it holds | Where |
|:---|:---|:---|
| **Map file** (`.json`) | One building: floors, rooms, people, devices, wiring, storage, camera views and the links to devices' own pages | Settings → Buildings: the download button in the building's row exports it; **Add building**, then **Import a map file**, imports one |
| **Catalog file** (`.zip`) | The models and their pictures, each model with the catalog ID it keeps wherever it goes | Inventory: **Catalog file** in the Export menu exports it; **Add model**, then **Import a catalog**, imports one |

**On this page**

- [Map files](#map-files)
- [Catalog files](#catalog-files)
- [Files to import on the first run](#files-to-import-on-the-first-run)

## Map files

### What a map file holds

A **map file** (`.json`) contains one building: floors, rooms, people, devices, wiring, storage, camera views and the
links to devices' own pages. Pictures and devices' files are not in the file, only their names: imported on the
installation it came from, a building finds its tracing images, reference photos and device files again; on another
installation it arrives without them (the import says how many files it left out).

Each device's model, and each held item's, is named in the file with its catalog ID beside its name, so a building
brought back after a model was renamed finds the model again; elsewhere, models are found by that ID (catalog files
carry it too) or by name, and a model the installation does not have is added, with the manufacturer, name and
category the file has for it.

### Previewing and importing

A map file chosen with **Import a map file** (in **Add building**, on Settings → Buildings) is looked inside first:
its preview is drawn over the list of buildings, and nothing is imported yet. **Import** then adds the building (Edit
on or not). Where a building of the same name is here already (however it is capitalized), the button is **Replace**,
which is Edit's: with Edit off the preview says **Turn on Edit** where Replace would be, and turning it on leaves the
preview as it is. **Cancel** closes the preview. A preview has an address of its own, which shows it again (to an
admin) for as long as the file is kept: until it is imported, and at least a day.

Exporting changes nothing, and needs no Edit: the download button in a building's row saves its map file.

### People in a map file

People are found by name, and left as they are (on the installation the file came from, those based in the building or
in none are known exactly, renamed since or not); where two share a name, the file says which it means (elsewhere by
their address or title), and the import says where it could not tell.

The file holds the people based in the building, in its rooms or in none of them, and each is based in it here too.

Replacing a building (backed up first) moves to it someone based in another building here, their rooms there let go,
and the import says so; a building new here moves nobody based in another: someone the file bases in it who shares a
name with a person based in another building here is added as another person, and the import says so (on the
installation the file came from, where its people are known exactly, they are left where they are, and the import says
whom).

Replaced, a building keeps the people based in it, in the rooms the file gives them or in none. Someone the file
brings in whose address another person already has, or a login is named by, comes in without it, and the import says
so.

### Devices' files, hidden buildings and older files

A device's files keep who added them and when and, in a building replaced on its own installation, who their links let
in (their own access, the network switch and a password). The file says whether its building is hidden (true or false:
anything else is refused); one made by an older version of Geneseeer is refused, to be exported again from an
up-to-date one. A file saved by an editor that begins it with a UTF-8 mark is read all the same.

### Replacing a building

Replacing a building from a map file backs up the data first (listed as **Before replacing a building**). The import
then says what went with the building as it was because the file does not name it (files kept with its devices and
pictures added since the file was made), and whom it added to People (someone deleted since). The building replaced
is still the same one: links to it still open it, and the backups know it as it was. **Put back** on a backup's page
(see [Backups](backups.md)) replaces a building the same way, from the map file the backup holds.

## Catalog files

A **catalog file** (`.zip`) contains the models and their pictures, each model with the catalog ID it keeps wherever
it goes. It is exported and imported on Inventory, by an admin: **Catalog file** in the list's Export menu, and
**Import a catalog** in **Add model**, which brings the file in as soon as it is chosen (Edit on or not). Importing
only adds: new models are added (with their IDs), and existing models, found by ID or else by name, gain any missing
picture, notes or links; a model renamed on one installation is still found on another.

The pictures are converted first, each once however many models it is given to, and the models worked out, while
everyone else goes on working; the models are then written in one short step (a catalog of 250,000 models in some 11
seconds, of which the database waits 4).

A file is refused, saying which, before anything is converted, if it holds any of these:

- a picture of more than 16 megapixels (or 20 MB);
- pictures that come to far more than a catalog's in all;
- more than 250,000 models, or a list of them larger than 512 MB (a catalog's take some 1 KB a model);
- one ID given to two models.

Of a model's links and of its supplies, the first 100 are imported, and the import says which models had more. A file
that cannot be imported whole changes nothing. Whatever an installation saves as a catalog file it imports: a catalog
larger than a file holds is not saved, and Inventory says why.

## Files to import on the first run

A new installation imports any map and catalog files found in its data folder's `start/` folder on the first run.

---

**Previous:** [Settings](settings.md) · **Next:** [Backups and restore](backups.md)
