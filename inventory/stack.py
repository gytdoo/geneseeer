"""The panel's stack, on the pages beside the map (the map's panel builds the same one in map.js).

Each level of the stack is a set of choices: Downloads' collections, the buildings, a building's devices, the types of
item. The one chosen at the deepest level is the heading, full size: what is open. The other choices at its level
stand about it as small rows, in their own order, the heading where it stands among them, so that another is one
press away; a level of more than FOLD choices (a district's buildings) folds away behind its heading instead, which
unfolds them under it when pressed and folds them again when pressed again, or (listed) stands open under it, the
heading first. A list of more than FIND has a box to find one in. The levels above are each the line of
the choice made there, which leads back up to it. What is a level down from the heading (a building's devices, a
collection's folders and tags) is listed under the stack as small rows that lead down: chosen, one becomes the
heading, its level's other choices about it, and the heading that was shrinks into its line. The page draws all of
it with _levels.html and _rows.html; stack.js (restack) moves it. A choice carries one key wherever it is drawn (a
row, the heading, a line), so that one is seen to become the other.

On a page whose list is narrowed in place (form[data-live] in ui.js), each choice also says what it sets there
(set: "name=value") and what it empties (clears: "name name"), so the page changes where it stands and the stack
moves; without the script each is an ordinary link.

A list may run to thousands (a district's people, a folder's files): of more than MOST, a page that says so (g, its
address) draws the first MOST, and its find box finds the others on the server as it is typed (find-<the list's
name>, a box of the page's live form: ui.js), so that a long list is found, never drawn whole.
"""

FOLD = 6            # the most choices a level shows about its heading before it folds them away behind it
FIND = 6            # the most rows a list shows before it is given a box to find one in
MOST = 100          # the most rows a list draws (or a long level holds, folded away): of more, its find box finds the rest


def address(g, **changes):
    """The page's address with these of its filters changed (an empty value takes one away): what a choice leads to,
    and {% narrowed %} in a template. Never carries an export along."""
    params = g.copy()
    params.pop('export', None)
    for key, value in changes.items():
        if value in ('', None):
            params.pop(key, None)
        else:
            params[key] = value
    return '?' + params.urlencode()


def choice(key, url, name, sub='', n=None, set='', clears='', icon='', tint='', picture='', person=None):
    """One choice of a level: its key, where it leads (and in place, what it sets and empties), what it is called,
    what is said under its name when it is the heading (sub) and how many it holds when it is a row (n), and its
    mark: a picture of it (a model's), a person's face or initials, or an icon on a tile, in a color of its own if it
    has one (a type of device)."""
    return {'key': key, 'url': url, 'name': name, 'sub': sub, 'n': n, 'set': set, 'clears': clears,
            'icon': icon, 'tint': tint, 'picture': picture, 'person': person}


def stack(up, choices, chosen, fold=None, said='', find='Find', listed=False, g=None):
    """The stack: up, the lines over the heading (the choice made at each level above, from the front down);
    choices, those at the heading's own level, in their order; chosen, the key of the one made there; said, what
    is said under the heading's name, if not its own. A level of more than FOLD choices folds away behind its
    heading; fold says so either way; listed: it stands open under the heading instead (the heading first, the
    others in their order), where nothing else is listed under the stack to make room for. find: what the box that
    finds one of a great many of them says. g: the page's address, for a level of more than MOST (find-level)."""
    head = next(c for c in choices if c['key'] == chosen)
    if said:
        choices = [{**c, 'sub': said} if c is head else c for c in choices]
        head = next(c for c in choices if c['key'] == chosen)
    long = len(choices) > FOLD if fold is None else fold
    folds, listed = long and not listed, long and listed
    at = choices.index(head)
    made = {'up': up, 'head': head, 'folds': folds, 'listed': listed, 'before': [] if long else choices[:at], 'after': [] if long else choices[at + 1:],
            'others': [c for c in choices if c is not head] if long else [], 'find': find if long and len(choices) > FIND else ''}
    if long and g is not None and len(made['others']) > MOST:
        cut = capped(made['others'], g, 'level')
        made.update(others=cut['rows'], finds=cut['finds'], found=cut['found'], left=cut['left'])
    return made


def folds_buildings(choices):
    """Whether a level of buildings folds away behind its heading: by how many buildings it holds (All buildings and No
    building beside them are not counted), so that a district of five or six stands about its heading wherever its
    buildings are a level (People, Inventory), as the map's front and Downloads' buildings have them."""
    return sum(c['key'] not in ('building:all', 'building:none') for c in choices) > FOLD


def among(choices, made):
    """The choices at a level with the one made among them: one that the counts leave out (a model whose files were
    all just deleted) is still the heading, put where its name would stand."""
    if made is None or any(c['key'] == made['key'] for c in choices):
        return choices
    from .models import natural
    return sorted([*choices, made], key=lambda c: natural(c['name']))


def rows(title, choices, find='Find', g=None):
    """A list under the stack, under a title: what is a level down from the heading, or a filter beside it, whose rows
    are marked as they are chosen (a choice "on"). find: what the box that finds one of a great many says. g: the
    page's address, for a list that may run to more than MOST (find-<its title>). Its title counts its rows but the
    one that is all of them (All buildings, All locations: building:all, where:)."""
    made = {'title': title, 'rows': choices, 'n': sum(not c['key'].endswith((':all', ':')) for c in choices), 'find': find if len(choices) > FIND else ''}
    if g is not None and len(choices) > MOST:
        made.update(capped(choices, g, title.lower().replace(' ', '-')))
    return made


def capped(choices, g, name):
    """Of a list of more than MOST, what is drawn: the first MOST of those its find box finds (find-<name> in the
    page's address: every word of it in a choice's name), all of them while nothing is typed; with what the box is
    called and holds (finds, found), and how many it finds besides (left)."""
    typed = ' '.join(g.get(f'find-{name}', '').split())[:80]
    words = typed.casefold().split()
    found = [c for c in choices if all(w in c['name'].casefold() for w in words)] if words else choices
    return {'rows': found[:MOST], 'finds': f'find-{name}', 'found': typed, 'left': max(len(found) - MOST, 0)}


def buildings(g, seen, counts=None, clears=''):
    """The choices of the front on a page that lists what is in the buildings (Inventory, People): every building,
    or one, as the map's front switches between them. seen: the buildings this login sees; counts: {id: how many
    each holds, and 'all': how many in all}, where they are known; clears: what going to another building lets go of."""
    let_go = dict.fromkeys(clears.split(), '')
    return [choice('building:all', address(g, building='', **let_go), 'All buildings', n=(counts or {}).get('all'), set='building=', clears=clears, icon='building')] + [
        choice(f'building:{b.pk}', address(g, building=b.pk, **let_go), b.name, n=(counts or {}).get(b.pk), set=f'building={b.pk}', clears=clears, icon='building')
        for b in seen]
