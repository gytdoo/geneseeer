"""The design center: every piece of the interface on one page, as the design core draws it.

The interface is built from one set of values (static/ui/tokens.css) and one set of pieces (static/ui/core.css,
frame.css, ui.js, stack.js). This page shows each of them in each of its states, so that a piece is looked up here rather
than made again. A piece that is wrong is put right in the core, and is then
right everywhere. Admins only: it changes nothing, but it is of no use to anyone else.
"""
from urllib.parse import quote

from django.shortcuts import render
from django.urls import reverse

from . import icons, stack
from .pages import admins_only

# What the page shows of the values: (the token, what it is for).
COLORS = [('--ground', 'the page'), ('--surface', 'cards, the panel'), ('--sunken', 'a well'), ('--ink', 'text'), ('--ink-2', 'a label, a note'), ('--ink-3', 'the quietest text'),
          ('--line-2', 'between rows'), ('--line', 'a division'), ('--line-strong', "a button's edge"), ('--edge', "a box's edge"),
          ('--main', 'pressed, chosen'), ('--main-ink', 'links'), ('--main-deep', 'hovered'), ('--main-line', 'an edge'), ('--main-soft', 'chosen'), ('--main-wash', 'hovered'),
          ('--highlight', 'work in hand'), ('--highlight-ink', 'as text'), ('--highlight-line', 'an edge'), ('--highlight-soft', 'a tint'), ('--highlight-wash', 'a wash'),
          ('--danger', 'cannot be undone'), ('--danger-soft', 'a tint'), ('--good', 'went through'), ('--good-soft', 'a tint'), ('--info', 'for information'), ('--info-soft', 'a tint')]
SIZES = [('--text-xs', '12', 'A label in small capitals'), ('--text-sm', '13', 'A note, a hint'), ('--text', '14', 'The text'), ('--text-md', '16', 'A heading within a card'),
         ('--text-lg', '20', 'The name of what is open'), ('--text-xl', '24', 'A number that sums something up')]
SPACES = [('--s-0', '2'), ('--s-1', '4'), ('--s-2', '8'), ('--s-3', '12'), ('--s-4', '16'), ('--s-5', '24'), ('--s-6', '32'), ('--s-7', '48')]
# A picture, for the pieces that show one: a hill under the sun, in the page itself.
PICTURE = 'data:image/svg+xml,' + quote('<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200"><path fill="#9cc7e0" d="M0 0h320v200H0z"/><circle cx="238" cy="56" r="26" fill="#f6d98b"/>'
                                        '<path fill="#6f9a7d" d="M0 170 90 78l62 60 44-34 124 84v12H0z"/></svg>')


@admins_only
def design_page(request):
    rows = [{'name': 'Access Point', 'role': 'Device', 'n': 1791, 'color': '#1f6feb', 'icon': 'wifi'}, {'name': 'Camera', 'role': 'Camera', 'n': 1271, 'color': '#a21caf', 'icon': 'camera'},
            {'name': 'Printer', 'role': 'Device', 'n': 230, 'color': '#7c3aed', 'icon': 'printer'}, {'name': 'Switch', 'role': 'Network equipment', 'n': 327, 'color': '#0f766e', 'icon': 'switch'},
            {'name': 'Wall Clock', 'role': 'Device', 'n': 12, 'color': '#475569', 'icon': 'clock'}]
    # The panel's stack (stack.py), as samples: lines over the heading (the section this page is under, and a layer in a
    # color of its own, a room's), the other choices at its level, and a list a level down and a filter under it.
    up = [stack.choice('appearance', reverse('settings_appearance'), 'Appearance', sub='Settings', icon='palette'),
          stack.choice('room', '#core', 'A layer above', sub='in its own color', icon='door', tint='#f6d98b')]
    picks = [stack.choice('other', '#core', 'Another at its level', n=12, icon='palette')]
    below = stack.rows('A level down', [stack.choice('down', '#core', 'A choice that leads down', n=3, icon='box'),
                                        stack.choice('tinted', '#core', 'In a color of its own', n=1, icon='printer', tint='#7c3aed')])
    return render(request, 'inventory/design.html', {'colors': COLORS, 'sizes': SIZES, 'spaces': SPACES, 'rows': rows, 'up': up, 'picks': picks, 'below': below, 'picture': PICTURE,
                                                    'file_kinds': [(icon, icons.KINDS[icon], ' '.join('.' + e for e in endings.split()[:4])) for icon, endings in icons.FILES.items()]})
