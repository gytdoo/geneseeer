"""The app's template tags and filters, which every template loads ({% load assets %}): icons, the page's Help,
sortable headings, linked mentions, the name and logo, and the rest.

{% asset 'inventory/map.js' %}: the file's address with a fingerprint of its contents on the end. Browsers keep
what they have fetched for a long time (see WHITENOISE_MAX_AGE), and pick up a changed file by themselves, since
its address has changed; nothing needs a hard refresh."""
import hashlib
import re
from functools import cache, lru_cache
from html import escape
from pathlib import Path
from urllib.parse import unquote

from django import template
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from inventory import access, appearance, icons, pages, stack
from inventory.models import Building, Device, Person, Product, Room, RoomType

register = template.Library()
_seen = {}


@register.simple_tag
def asset(path):
    if settings.DEBUG or path not in _seen:             # worked out once; while developing, every time
        found = finders.find(path)
        _seen[path] = hashlib.sha1(Path(found).read_bytes()).hexdigest()[:10] if found else ''
    return f'{static(path)}?v={_seen[path]}'


@register.simple_tag(takes_context=True)
def narrowed(context, **changes):
    """{% narrowed kind='Printer' %}: this page's address with these filters changed, as "?kind=Printer&q=lab".
    An empty value takes a filter away. Never carries "export" along. (As stack.address makes it.)"""
    return stack.address(context['request'].GET, **changes)


def _sort(context, key, label, steps=None, names=None):
    """A link that sorts the page's list, and how the list stands by it now ('ascending', 'descending' or '')."""
    now = context.get('sort', '')
    if steps:                       # a column that holds several things sorts by each of them in turn
        to = steps[(steps.index(now) + 1) % len(steps)] if now in steps else steps[0]
        on = names.get(now.lstrip('-')) if now in steps else None
        title = f'Sort by {names[to.lstrip("-")].lower()}' + (' (descending)' if to.startswith('-') else '')
        label = on or label
    else:
        name = key.lstrip('-')
        other = name if key.startswith('-') else '-' + name
        to, on, title = (other if now == key else key), now.lstrip('-') == name, f'Sort by {label.lower()}'
    way = ('descending' if now.startswith('-') else 'ascending') if on else ''
    arrow = mark_safe(f'<span class="dir" aria-hidden="true">{"↓" if way == "descending" else "↑"}</span>') if on else ''
    link = format_html('<a href="{}" data-set="sort={}" data-keep class="sort"{} title="{}">{}{}</a>',
                       narrowed(context, sort=to), to, mark_safe(' aria-current="true"') if on else '', title, label, arrow)
    return link, way


@register.simple_tag(takes_context=True)
def sortlink(context, key, label):
    """{% sortlink 'name' 'Name' %}: a link that sorts the page's list by one thing and, pressed again, the other
    way round. A key with a - in front starts with the largest ('-qty'). While it is the sort in force (the page's
    "sort") the link is marked, with an arrow for which way. Used in the Sort menu; a column heading is {% th %}."""
    return _sort(context, key, label)[0]


@register.simple_tag(takes_context=True)
def th(context, key, label, *more, cls=''):
    """{% th 'name' 'Name' %}: the heading of a column the server sorts by, as every list has them: a link that
    sorts by it and, pressed again, the other way round, with aria-sort saying how the list stands. A key with a
    - in front starts with the largest. cls: the cell's class ('n' for numbers).
    {% th 'email' 'Contact' 'Email' 'phone' 'Phone' %}: a column that holds several things sorts by each in turn
    (after its own name: a key and what it is called, for each); while one of them is the sort in force the
    heading says which."""
    if more:
        keys = [(key, more[0])] + list(zip(more[1::2], more[2::2]))
        link, way = _sort(context, key, label, [step for k, _ in keys for step in (k, '-' + k)], dict(keys))
    else:
        link, way = _sort(context, key, label)
    return format_html('<th{}{}>{}</th>', format_html(' class="{}"', cls) if cls else '', format_html(' aria-sort="{}"', way) if way else '', link)


@register.simple_tag
def sorter(label, cls='', way=''):
    """{% sorter 'Name' %}: the heading of a column in a list that is all on the page: pressed, it sorts the rows by
    it there and then (ui.js), and the other way round when pressed again. (A link that is a button, not a button:
    it must go on working inside a page of settings that is switched off for reading.) way: how the rows the page
    draws stand by it, where the server put them in its order ('ascending'), said as a heading that sorted them is."""
    return format_html('<th{}{}><a href="#" role="button" class="sort" title="Sort by {}">{}</a></th>', format_html(' class="{}"', cls) if cls else '',
                       format_html(' aria-sort="{}"', way) if way else '', label.lower(), label)


@register.simple_tag
def sortmenu(table, *columns):
    """{% sortmenu 'exports' 'Building:ascending' 'Floors' %}: the Sort menu of a list that is all on the page, in its bar
    (table: the list's id), as the lists the server sorts have theirs (_listtools.html). A choice for each heading named
    ({% sorter %}), which is a press on that heading: the rows are sorted by it there and then (ui.js), and the other
    way round when it is taken again. A phone draws a list as cards, which have no headings: there the menu is how
    it is sorted. A column the server put the rows in order by says which way after a colon, as its heading does
    (way=); the menu says the order in force, as it stands and after every sort."""
    choices, said = [], ''
    for column in columns:
        label, _, way = column.partition(':')
        if way:
            said = f': {label}'
        choices.append(format_html('<a href="#" role="button" class="sort" data-by="{}"{} title="Sort by {}">{}{}</a>', label, mark_safe(' aria-current="true"') if way else '',
                                   label.lower(), label, format_html('<span class="dir" aria-hidden="true">{}</span>', '↓' if way == 'descending' else '↑') if way else ''))
    return format_html('<details class="menu sorts" data-sorts="{}"><summary title="Sort">{} <span>Sort<span data-said>{}</span></span> <span class="chev">{}</span></summary>'
                       '<div class="pop choices">{}</div></details>', table, _icon('sort'), said, _icon('chevron'), mark_safe(''.join(choices)))


@register.filter
def chars(said, least=4, upto=40):
    """size="{{ p.role|chars }}": the room a box in a row of a list asks for, in letters: as many as it says, no fewer
    than least and no more than 40 (upto: more, for notes that fold, {% grows %}). A box is then as wide as its words
    where its list has the room, and the columns of a list being edited are the columns it has when it is read: one of
    long names is wide, one of short titles is not, whatever the list is of. (This is what a box asks for. How narrow it
    may be made is the stylesheet's to say, and is the same whatever it holds; while it is typed in it keeps its width:
    nothing moves under the keyboard.)"""
    return max(int(least), min(len(str(said or '')), upto))


@register.filter
def most(found):
    """{{ found|most }}: how many rows of a list of this many one page draws at the most (pages.MOST). (Nothing, of
    a page that counts none: its list has no foot.)"""
    try:
        return min(int(found), pages.MOST)
    except (TypeError, ValueError):
        return 0


@register.filter
def num(n):
    """{{ total|num }}: a count as it is written: 24,828."""
    try:
        return f'{int(n):,}'
    except (TypeError, ValueError):
        return n


@register.simple_tag
def grows(*name, said='', least=10, one=False, label='', ending='', hint='', most=0, warns='', cls='', required=False, form=''):
    """{% grows 'f' f.pk '-notes' said=f.notes label='Notes on '|add:f.filename %}: a box whose words fold onto as many
    lines as they take (.grows, core.css), as they do when they are read, so that none of what is being changed is out of
    sight. Every box for notes is one, and they keep the lines they are typed on (models.kept_lines). one: a name
    where its place is narrow (a row, a card, a heading): one line of text that folds, in which Enter saves, as in any
    other box of one line (ui.js). name: the box's, in parts. least: the fewest letters its width asks for (chars; notes
    ask for more at the most than a name does: they run longer, and a wide list has the room);
    ending: a file's, which stands after the box and is not changed in it; warns: what renaming it does, asked about before
    Save; cls: of the piece, as "title" for the name at a heading."""
    said = str(said or '')
    also = (('placeholder', hint), ('aria-label', f'{label}, before {ending}' if ending else label), ('maxlength', most), ('data-warns', warns), ('form', form))
    return format_html('<span class="grows{}" data-said="{}"{}><textarea name="{}" rows="1" cols="{}"{}{}{}>\n{}</textarea></span>', f' {cls}' if cls else '', said, format_html(' data-hint="{}"', hint) if hint and not one else '',
                       ''.join(str(part) for part in name), chars(said, least, 40 if one else 64), format_html_join('', ' {}="{}"', [(key, value) for key, value in also if value]),
                       mark_safe(' data-one spellcheck="false" autocomplete="off"') if one else '', mark_safe(' required') if required else '', said)


@register.filter
def dial(number):
    """{{ p.phone|dial }}: a phone number as a link dials it: its digits (and a leading +) alone."""
    number = str(number or '')
    return ('+' if number.strip().startswith('+') else '') + ''.join(c for c in number if c.isdigit())


@cache
def _page(name):
    """The address of a page of the app that is about one thing, with {} where that thing's number goes ('person':
    '/people/{}/'). Worked out once: a long list mentions hundreds of people and models, each a link to its page."""
    return reverse(name, args=[987654321]).replace('987654321', '{}')


@cache
def _map():
    return reverse('map')


@register.simple_tag(takes_context=True)
def ref(context, thing, to=None, says=''):
    """{% ref room %}: a mention of a room, a building, a device, a person or a model, as one is shown everywhere:
    a chip with the thing's own mark (the room's color on the map, the device's badge, the person's initials, the
    model's picture) that leads to it, on the map or to its page. Where the reader may not open that page the
    chip stands without a link, and nothing is written for nothing. (The map's panel names things as links.) A local
    account (a login) is its account icon and its username, and leads nowhere: it has no page.
    to: where it leads instead, a place of the page it is on (Downloads' Whose and For, to the thing's own files there),
    gone to in place as the stack's choices are (data-go), the stack a level down; says: its title, where the page has
    something to say of it (how a building's manager stands).
    (Written out by hand rather than through format_html: a page of a hundred rows makes several of these a row.)"""
    led, told = to, says
    if isinstance(thing, Room):
        request = context.get('request')            # (the room types are asked for once for a page, however many rooms it mentions)
        colors = getattr(request, 'room_colors', None)
        if colors is None:
            colors = {key: kind.color for key, kind in RoomType.known().items()}
            if request is not None:
                request.room_colors = colors
        color = colors.get(thing.kind)
        mark = f'<span class="sw" style="--tint:{escape(color)}"></span>' if color else '<span class="sw"></span>'
        label, to = thing.label or 'Room', f'{_map()}?floor={thing.floor_id}&room={thing.pk}'
        says = f'{label}: show on the map'
    elif isinstance(thing, Building):
        mark, label, to, says = _icon('building'), thing.name, f'{_map()}?building={thing.pk}', f'{thing.name}: show on the map'
    elif isinstance(thing, Device):
        mark = f'<span class="minidev" style="--tint:{escape(thing.type.color)}">{icons.svg(thing.type.icon)}</span>'
        label, to, says = thing.name, f'{_map()}?floor={thing.floor_id}&device={thing.pk}', f'{thing.name} ({thing.type.name}): show on the map'
    elif isinstance(thing, Person):
        shows = thing.photo and context.get('sees_people')       # (their photo goes with the People pages: without those, their initials)
        inside = f'<img src="{escape(thing.photo.url)}" alt="">' if shows else escape(thing.initials)
        mark = f'<span class="avatar">{inside}</span>'
        label, to, says = thing.name, _page('person').format(thing.pk) if context.get('sees_people') else '', f'Open {thing.name}'
    elif isinstance(thing, Product):
        mark = f'<img class="thumb" src="{escape(thing.picture_url)}" alt="">' if thing.picture else _icon('box')
        label, to, says = thing.label, _page('model').format(thing.pk) if context.get('sees_inventory') else '', f'Open {thing.label}'
    elif isinstance(thing, get_user_model()):
        mark, label, to, says = f'<span class="avatar">{_icon("user")}</span>', thing.username, '', ''
    else:
        return ''
    if isinstance(thing, (Room, Building, Device)) and not context.get('sees_map', True):
        to = ''                                     # (a role without the map is named these, and not led to it)
    kind = 'ref ref-device' if isinstance(thing, Device) else 'ref'          # (a device's name is kept on one line: core.css)
    if led:
        to, says = led, told or f"Open {label}'s files"
    elif told:
        says = told
    if not to:
        titled = f' title="{escape(told)}"' if told else ''
        return mark_safe(f'<span class="{kind}"{titled}>{mark}<span>{escape(label)}</span></span>')
    here = ' data-go data-down' if led else ''
    return mark_safe(f'<a class="{kind}" href="{escape(to)}" title="{escape(says)}"{here}>{mark}<span>{escape(label)}</span></a>')


@lru_cache(maxsize=256)
def _icon(name):
    return mark_safe(f'<span class="ico">{icons.svg(name)}</span>')


@register.filter
def filekind(name):
    """What a file of this name is called, where it has no preview to say it (icons.KINDS)."""
    return icons.kind_of(name)


@register.filter
def fileicon(name):
    """{% icon f.filename|fileicon %}: the icon of a file's kind, by its name (icons.of_file)."""
    return icons.of_file(name)


@register.simple_tag
def icon(name):
    """{% icon 'printer' %}: one of the app's line icons, sized by the text around it."""
    return _icon(name)


class Help(template.Node):
    def __init__(self, body):
        self.body = body

    def render(self, context):
        # Open on every page or on none: left open, it is open on the next page too, until it is closed (ui.js keeps
        # the cookie "help"). data-kept: drawn open as it was left, so it does not open again before the reader's eyes.
        request = context.get('request')
        opened = ' open data-kept' if request is not None and access.cookie(request, 'help') == 'open' else ''
        return (f'<details class="fold" id="help"{opened}><summary><span class="ico">{icons.svg("help")}</span><span>Help</span>'
                f'<span class="chev"><span class="ico">{icons.svg("chevron")}</span></span></summary>'
                f'<div class="helpbody">{self.body.render(context)}</div></details>')


@register.simple_tag(takes_context=True)
def kept(context, key):
    """{% kept 'loginperms' %} in a <details>: drawn open, as it was, when the page is drawn again with it open (the
    Edit switch, a Save: ui.js says which were open in the short-lived cookie "kept"), so that it does not close and
    open again before the reader's eyes. data-kept: it does not arrive as a newly opened one does."""
    request = context.get('request')
    said = unquote(access.cookie(request, 'kept')) if request is not None else ''
    return mark_safe(' open data-kept') if str(key) in said.split('\n') else ''


@register.tag(name='help')
def help_block(parser, token):
    """{% help %}…{% endhelp %}: the page's help, the app's one way of offering guidance. A page says what a control
    is in a line at most; anything longer (how something works, steps to set it up) goes here. Every page has one,
    in its panel's foot ({% block foot %}: under the panel, and on a phone under the stage; the map's is made by map.js
    the same way): called Help,
    closed until it is asked for, and then open on every page until it is closed again."""
    if len(token.split_contents()) != 1:
        raise template.TemplateSyntaxError('{% help %} takes nothing: every page\'s help is called Help.')
    body = parser.parse(('endhelp',))
    parser.delete_first_token()
    return Help(body)


@register.filter
def parts(said):
    """{{ d.specs|parts }}: "8 GB · 256 GB" as it is, with each part kept whole: a line too short for all of it is
    broken between the parts, never between a number and what it counts. All of it is one piece: a row of a list
    drawn as a card lays out each piece of a cell apart, and the dots would stand apart from the parts."""
    kept = format_html_join(' · ', '<span class="keep">{}</span>', ((part,) for part in str(said).split(' · ') if part))
    return format_html('<span>{}</span>', kept) if kept else kept


@register.filter
def breakable(address):
    """{{ email|breakable }}: an email address that, on a line too short for it, is broken at its @ and not in the
    middle of a name; the path of a folder, broken after a slash; a file's name, broken before its ending ("Announcement"
    over ".m4a") unless its last word is a short one, which goes to the next line whole ("guide.pdf"); or a file's
    SHA-256, broken after every eighth of its letters, so that its lines are as long as each other and can be compared a
    group at a time."""
    name, at, host = str(address).partition('@')
    if at:
        return format_html('{}<wbr>{}{}', name, at, host)
    ending = '' if re.search(r'\s\S{1,12}$', name) else r'[^/\\]+?(?=\.[^./\\]+$)|'
    parts = re.findall('.{8}', name) if re.fullmatch('[0-9a-f]{64}', name) else re.findall(rf'[^/\\]*[/\\]+|{ending}[^/\\]+', name)
    return format_html_join(mark_safe('<wbr>'), '{}', ((part,) for part in parts))


@register.simple_tag
def logo():
    """{% logo %}: this copy's logo, sized by its container: the picture it was given on Settings → Appearance (plated:
    one a dark page would lose, which stands on a light plate there), or the mark that comes with the program, which
    takes the text color."""
    if appearance.logo_file():
        return format_html('<span class="mark plated"><img src="{}" alt=""></span>' if appearance.logo_plated() else '<span class="mark"><img src="{}" alt=""></span>', appearance.logo_address())
    return mark_safe(f'<span class="mark">{icons.logo()}</span>')


@register.simple_tag
def site_name():
    """{% site_name %}: what this copy is called (Geneseeer, until Settings → Appearance says otherwise)."""
    return appearance.name()


@register.simple_tag
def cookies():
    """{% cookies %}: what begins the name of every cookie of this copy (access.cookie_name), for the pages' scripts,
    which keep theirs by what each is and read the rest by the same names (ui.js: cookie, setCookie)."""
    return settings.COOKIE_PREFIX


@register.simple_tag(takes_context=True)
def theme_switch(context):
    """{% theme_switch %}, in the menu under the login's name: Auto, Light or Dark, the one this browser has
    marked. Each choice holds what the page's head is told for it (access.THEMES), which is how choosing changes
    the page it is done on (ui.js); the browser keeps it, and the pages after come as chosen ({% look %}). They are
    no form's (form=""): the menu they stand in is the form that logs out, and Enter on a choice would send it."""
    now = access.theme(context.get('request'))
    return format_html('<div class="viewswitch" role="radiogroup" aria-label="Theme">{}</div>', format_html_join(
        '', '<label title="{}"><input type="radio" name="theme" form="" value="{}" data-media="{}" data-scheme="{}"{}>{}</label>',
        ((about, value, *access.THEMES[value], mark_safe(' checked' if value == now else ''), said) for value, said, about in access.THEME_NAMES)))


@register.simple_tag(takes_context=True)
def cables_by_night(context):
    """{% cables_by_night %}, in the head of the map's page: the kinds of cable as a dark page draws them
    (appearance.cables_by_night), under the condition the rest of the dark values are asked for under and marked
    as they are ({% look %}), so that a theme chosen in the menu reaches these too."""
    return format_html('<style media="{}" data-theme>{}</style>', access.THEMES[access.theme(context.get('request'))][0], mark_safe(appearance.cables_by_night()))


@register.simple_tag(takes_context=True)
def look(context):
    """{% look %}, in a page's head, after the stylesheets: the browser tab's icon; this copy's colors where they are
    not the stylesheet's own; and the dark values (dark.css, then this copy's colors as the night has them), asked
    for under the condition of the theme this browser chose (access.theme): while its system is dark, always, or
    never. They are in every page whichever it is, so that the choice changes the page it is made on: data-theme
    marks what holds that condition, which the menu rewrites (ui.js)."""
    colors, by_night = appearance.css(), appearance.css(dark=True)
    when, scheme = access.THEMES[access.theme(context.get('request'))]
    return format_html('<link rel="icon" href="{}">{}<meta name="color-scheme" content="{}"><link rel="stylesheet" href="{}" media="{}" data-theme>{}', appearance.logo_address(),
                       mark_safe(f'<style>{colors}</style>') if colors else '', scheme, asset('ui/dark.css'), when,
                       format_html('<style media="{}" data-theme>{}</style>', when, mark_safe(by_night)) if by_night else '')
