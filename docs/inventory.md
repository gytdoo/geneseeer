[Geneseeer](../README.md) › [Documentation](README.md) › Inventory and models

# Inventory and models

Every device and item in one list, and the catalog of models they are recorded by.

![Inventory: a school's devices as a list, with their models, rooms, people and addresses](screenshots/inventory.png)

**On this page**

- [The Inventory list](#the-inventory-list)
- [Model pages](#model-pages)
- [One entry per model](#one-entry-per-model)
- [The model picker](#the-model-picker)
- [Devices and their models](#devices-and-their-models)
- [Other details](#other-details)
- [Pictures](#pictures)

## The Inventory list

Inventory lists every device on the map together with the contents of carts, storage and what people carry.

- **Filters** (in the panel on the left) narrow the list by type, by location (on the map, in a cart, with a person,
  in storage) and by building, and can include catalog models that are not in use. Types and locations each show a
  count. Filters apply immediately. A type opened for every building lists the buildings it is in, each with how much
  of it is there; one of them, opened, is a level down from the type.
- **Sort** orders the results. Cards sort by quantity, name or manufacturer; the list sorts by type, name, quantity,
  location, assigned person (by last name, as People is) or IP address. It comes sorted by type, or by name where one
  type is chosen. In the list, column headings also sort. Select the same option again to reverse the order.
- **Cards** shows a section for each type with a card for each model, its count and where the items are. Devices with
  no model assigned share one card per type. **List** shows one row per item, with links to its building, room and
  assigned person. It has the columns its rows fill: a list of access points has no Quantity or Specs column, and
  the building chosen in the panel is not repeated in every row. Sorting by a column always shows it.
- A long list shows its first 100 rows, with **Show more** and **Show all** under them, and Cards its first 100 cards
  the same way. One page shows 2,000 rows at the most: a longer list offers **Show 2,000**, and is searched, filtered
  or sorted to reach the rest. Counts and exports always cover everything that matches.

### Export

**Export** (the download icon at the end of the buttons over the list) downloads the current results as Excel, CSV or PDF, a row for
each item, in the order of the current sort (cards sorted by manufacturer are exported by type). Until a long list
begins to download, its choice in the menu says **Making the file…**. Exports are noted in the activity log with who
made them.

| Format | What it holds |
|:---|:---|
| Excel | Text is as typed and counts are numbers; text that starts like a formula (`=`, `+`, `-`, `@`, a tab or a carriage return) is kept as text, and runs nothing even once edited |
| CSV | Text that starts like a formula starts with an apostrophe instead |
| PDF | Carries its own typeface (DejaVu Sans), so names in Latin, Greek and Cyrillic letters print as typed, accents and all; letters it lacks (Chinese, say) print as boxes |

### The catalog file

For an admin, the Export menu also has **Catalog file**: every model with its picture as one file (`.zip`), to move
them to another installation of Geneseeer. **Import a catalog**, at the head of **Add model**, brings one in as soon
as it is chosen, Edit on or not; it only adds the models that are missing, and what a model here lacks. More in
[Map files and catalog files](map-and-catalog-files.md#catalog-files).

### Editing the list

- **Add model** over the list adds a device model or a supply to the catalog, Edit on or not (adding needs no Edit,
  which is for changing and deleting what is there). With Edit on, a model's card takes its manufacturer and name, and
  the list's rows are editable:
  - a device: name, model, assigned person, memory and storage, IP address and notes;
  - a line in a cart, in storage or with a person: quantity, model, memory and storage and notes, and the trash icon
    deletes it on Save.
- Save sends only the rows that were changed, so saving is as quick in a list of thousands as in a short one.
- A device's location is changed on the map. The move icon at the end of its row opens the map with Edit on and Move
  started for that device: click where it should go.

## Model pages

A model's page shows where every item of that model is: each device on the map by its name, with its building
and room, and each line held in storage, in a cart or by a person with its quantity (the first 100, with **Show
more**; its **Sort** menu and headings sort all of them). It links to **guides and manuals**, and lists its
**supplies** (toner, ink, lamps, chargers) with the number in stock. A supply is its own catalog entry with its own
page. With Edit on, the model's name, picture, links and supplies are edited in place on its page. A link is a line of
its own: a name (optional) and the address. Clear the address to remove it.

A model's page lists the buildings its devices and items are in, with how many each holds; choosing one narrows
Locations to that building. The model's **Files** (a driver, firmware, a manual: for every device of it) stand in the
panel with what is known of it, over that list.

## One entry per model

Each model is in the catalog once. Two names that differ only in capitals, spaces or punctuation ("ASUS Chromebook
CR-1", "Asus Chromebook CR1") are one name: adding or renaming a model to a name the catalog has is refused, and says
which model has it. A model entered twice is put right with **Merge into**, at the foot of its page with Edit on
(beside Delete): select the other entry, and Save moves this model's devices, held items, files (renamed "(2)" where
the other has a file of that name), supplies and links there, fills in the category, notes and picture where the other
has none, and deletes this one. Devices that went by its name take the other's. Deleting or merging a model takes a
login that is shown everything recorded with it: every building and type its devices are in, and its files.

## The model picker

**Selecting a model** anywhere opens a picker with pictures: models already in use first, a search box and categories.
It opens on the category that fits what the model is for (a switch's model: the switches). Items that are not catalog
models (for example, chargers) can be entered as text. With more than 5,000 models in the catalog, the search is done
by the server as you type, and the picker shows the first 150 found. The catalog is loaded once per page, and the
browser keeps it until a model is added, changed or deleted. A model selected is saved as that model even if it is
renamed meanwhile. Text entered is taken exactly as it is written: it is a catalog model only if it is that model's
name (capitals, spaces and punctuation aside), or its name without the manufacturer where only one model has that
name. Nothing is guessed from part of a name.

## Devices and their models

- A device needs a name or a model. If the name is empty, the device is shown by its model name, and follows the
  model's renames (and a merge) until it is given a name of its own or another model.
- **A device is placed by its model.** The map's place tool (beside the pencil, with Edit on) opens on **Select a
  model…**: the model chosen is in hand, and a click on the map puts one down, its type, name and picture all coming
  from the model. It stays in hand from one visit to the next, under its current name if it is renamed meanwhile; one
  deleted or merged since says so when it would be placed. A name entered as text is placed as a new model the first
  time, which is then the model in hand. A type with no model can still be placed from the same menu. In a device's
  panel the model stands first, under its name, and picking another brings the type with it. The type is the device's
  icon beside them: with Edit on it is a button that opens the types, each by its marker and name. Who the device is
  assigned to stands under the model. A model added by entering
  its name, here or in a device's panel, is noted in the activity log with the device it was entered for.
- A device has no status of its own: how it is used is where it stands (on the map, in a room, it is there to be used;
  in storage, it is a spare).

## Other details

- **Storage** is placed on the map like a device: a shelf, closet or cupboard with a name, notes and a list of
  contents (quantity, model, memory, storage and notes). Its contents count as "in storage".
- **Editing in place.** With Edit on, a panel keeps the layout it is read in: each part is typed into where it stands,
  and what is not there yet has a place to add it where it would go (a cart's next line, a line's memory and notes, a
  serial number). The jacks of a wall plate stand in the panel's stack about the one open, with a row to add another.

## Pictures

**Pictures** are converted on upload to WebP at a standard size:

| Picture | Its size |
|:---|:---|
| A model's | 640 pixels |
| A person's | 480 pixels |
| A reference photo | 1600 pixels |
| A tracing image | 4000 pixels |

PNG, JPEG, WebP and GIF uploads are accepted, up to 50 megapixels (a photo, a JPEG, of any size a phone takes); only
the picture is kept, whatever else a file carries. A model's picture is shown without the empty border around the
product, white or transparent, so that the product fills its space.

---

**Previous:** [The map](map.md) · **Next:** [People](people.md)
