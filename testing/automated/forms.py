"""A page's form as a browser has it, and what the page's script would send of it with a Save (ui.js: toSend),
worked out from the page's HTML alone. So a test can save a page the way the page itself does: with the names the
template gave its boxes, and only the boxes a Save would send.

    form = tracked(self.client.get('/people/').content.decode())
    form.named('p3-role')[0].value = 'Principal'
    self.client.post('/people/', form.to_send(), HTTP_X_REQUESTED_WITH='fetch')
"""
from html.parser import HTMLParser

EMPTY = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}       # tags that hold nothing


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children, self.text = tag, dict(attrs), parent, [], ''

    def above(self):
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def all(self):
        yield self
        for child in self.children:
            yield from child.all()

    def words(self):
        return self.text + ''.join(child.words() for child in self.children)

    def classes(self):
        return (self.attrs.get('class') or '').split()


class Page(HTMLParser):
    """A page's elements as a tree. problems: what a browser would have had to put right (a form inside a form),
    which a test of the page holds to be none (Form.problems)."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = self.at = Node('', {}, None)
        self.problems = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == 'form' and any(node.tag == 'form' for node in [self.at, *self.at.above()]):
            self.problems.append('a form inside a form')
        if tag == 'option' and self.at.tag == 'option':           # (an option ends where the next begins)
            self.at = self.at.parent
        node = Node(tag, attrs, self.at)
        self.at.children.append(node)
        if tag not in EMPTY:
            self.at = node

    def handle_startendtag(self, tag, attrs):
        self.at.children.append(Node(tag, attrs, self.at))

    def handle_endtag(self, tag):
        node = self.at
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.at = node.parent

    def handle_data(self, data):
        self.at.text += data


class Box:
    """One thing of a form that has a name: what it held when the page was drawn (.drawn) and what it holds now (.value)."""

    def __init__(self, node):
        self.name, held = node.attrs['name'], node.attrs
        self.type = (held.get('type') or 'text').lower() if node.tag == 'input' else node.tag
        above = list(node.above())
        self.in_row = any('data-row' in up.attrs for up in above)
        # In a form that adds something new, or a box that adds one thing to what stands beside it and does nothing
        # else (input.addchip: something a person carries, by its model).
        self.adds = any(up.tag == 'details' and 'add' in up.classes() for up in above) or (node.tag == 'input' and 'addchip' in node.classes())
        self.disabled = 'disabled' in held or any(up.tag == 'fieldset' and 'disabled' in up.attrs for up in above)
        if node.tag == 'select':
            self.choices = [(option.attrs.get('value', option.words().strip()), 'selected' in option.attrs) for option in node.all() if option.tag == 'option']
            chosen = [value for value, selected in self.choices if selected]
            self.drawn = chosen[0] if chosen else self.choices[0][0] if self.choices else ''
        elif node.tag == 'textarea':
            self.drawn = node.words().removeprefix('\n')           # (the line break straight after the tag is no part of what is in it)
        elif self.type in ('checkbox', 'radio'):
            self.drawn, self.on = 'checked' in held, held.get('value', 'on')
        else:
            self.drawn = held.get('value', '')
        self.value = self.drawn

    def as_drawn(self):
        return str(self.value).lower() == str(self.drawn).lower() if self.type == 'color' else self.value == self.drawn

    def __repr__(self):
        return f'<{self.type} {self.name}={self.value!r}>'


class Form:
    def __init__(self, node, page):
        self.problems = page.problems
        named = [box for box in page.root.all() if box.tag in ('input', 'select', 'textarea') and box.attrs.get('name')]
        # (A box belongs to the form it stands in, or to the one it names: form="…".)
        self.boxes = [Box(box) for box in named if (box.attrs['form'] == node.attrs.get('id') if 'form' in box.attrs else node in box.above())]
        for box in self.boxes:              # (a radio button chosen lets go of the others of its name)
            box.group = [other for other in self.boxes if other.type == 'radio' and other.name == box.name] if box.type == 'radio' else []

    def named(self, name):
        return [box for box in self.boxes if box.name == name]

    def held(self):
        """What a browser would send of it, whole: (name, value) in the order of the page."""
        out = []
        for box in self.boxes:
            if box.disabled or box.type in ('submit', 'button', 'image', 'reset', 'file'):
                continue
            if box.type in ('checkbox', 'radio'):
                if box.value:
                    out.append((box.name, box.on))
            else:
                out.append((box.name, box.value))
        return out

    def to_send(self):
        """What the page's Save sends, as {name: [values]}: of a row of a list only the boxes that were changed, and
        a box that was ticked and no longer is, said empty (ui.js: toSend)."""
        same = {}
        for box in self.boxes:
            same[box.name] = same.get(box.name, True) and box.in_row and box.as_drawn()
        sent = [(name, value) for name, value in self.held() if not same[name]]
        have = {name for name, _ in sent}
        sent += [(box.name, '') for box in self.boxes if box.type == 'checkbox' and box.in_row and not box.disabled and box.drawn and not box.value and box.name not in have]
        out = {}
        for name, value in sent:
            out.setdefault(name, []).append(value)
        return out


def tracked(html):
    """The form a page saves with its one Save (data-track), or None."""
    page = Page(html)
    return next((Form(node, page) for node in page.root.all() if node.tag == 'form' and 'data-track' in node.attrs), None)
