"""Plain geometry on a floor. Points are [x, y] in feet; nothing here knows about the database.

The map page has the same rules in static/inventory/geometry.js, to show what will be allowed before anything
is sent. These have the last word.
"""
EPS = 1e-6
FAR = 50000         # feet from a floor's starting point: nothing is put further out than this
MOST_CORNERS = 200  # of a room's outline
MOST_POINTS = 500   # along a cable


def is_path(value):
    """Whether this is a list of [x, y] pairs of ordinary numbers."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(value, list) and all(
        isinstance(p, (list, tuple)) and len(p) == 2 and number(p[0]) and number(p[1]) for p in value)


def in_reach(points):
    """Whether every point is within reach of the floor's starting point. (NaN is not within anything.)"""
    return all(abs(v) <= FAR for p in points for v in p)


def area(points):
    """The floor area of an outline, in square feet."""
    total = 0
    for (x1, y1), (x2, y2) in _edges(points):
        total += x1 * y2 - x2 * y1
    return abs(total) / 2


def inside(poly, x, y):
    """True if the point is within the outline (a point exactly on the outline may go either way)."""
    hit = False
    for (xi, yi), (xj, yj) in _edges(poly):
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
    return hit


def crosses_itself(points):
    """True if two sides of an outline that are not neighbors cross: a figure of eight, not a room."""
    edges = _edges(points)
    for i, (p1, p2) in enumerate(edges):
        for p3, p4 in edges[i + 2:len(edges) - (1 if i == 0 else 0)]:      # (the last side is the first one's neighbor too)
            d1, d2, d3, d4 = _cross(p3, p4, p1), _cross(p3, p4, p2), _cross(p1, p2, p3), _cross(p1, p2, p4)
            if ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)):
                return True
    return False


def overlap(a, b):
    """True if two outlines share floor space. Sharing a wall or a corner does not count."""
    (ax0, ay0, ax1, ay1), (bx0, by0, bx1, by1) = bounds(a), bounds(b)
    if ax1 <= bx0 + EPS or bx1 <= ax0 + EPS or ay1 <= by0 + EPS or by1 <= ay0 + EPS:
        return False                # not even their boxes meet: most pairs of rooms on a floor, settled at a glance
    if sorted(map(tuple, a)) == sorted(map(tuple, b)):
        return True                 # the same outline twice
    for p1, p2 in _edges(a):
        for p3, p4 in _edges(b):
            d1, d2 = _cross(p3, p4, p1), _cross(p3, p4, p2)
            d3, d4 = _cross(p1, p2, p3), _cross(p1, p2, p4)
            if ((d1 > EPS and d2 < -EPS) or (d1 < -EPS and d2 > EPS)) and \
                    ((d3 > EPS and d4 < -EPS) or (d3 < -EPS and d4 > EPS)):
                return True
    return (any(_where(p, b) == 'in' for p in _samples(a))
            or any(_where(p, a) == 'in' for p in _samples(b)))


def bounds(poly):
    """The smallest upright rectangle round an outline: its least x and y, then its greatest."""
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _on_edge(p, a, b):
    if abs(_cross(a, b, p)) > EPS:
        return False
    return (min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
            and min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS)


def _edges(poly):
    return [(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]


def _where(p, poly):
    """'edge' if the point is on the outline, else 'in' or 'out'."""
    if any(_on_edge(p, a, b) for a, b in _edges(poly)):
        return 'edge'
    return 'in' if inside(poly, *p) else 'out'


def _samples(poly):
    """Points that are in or on the outline: corners, edge midpoints, midpoints between corners, and its middle."""
    pts = list(poly) + [[sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)]]
    if len(poly) > 24:              # a many-cornered outline: its edges' midpoints are plenty, and every pair is too slow
        pts += [[(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] for a, b in _edges(poly)]
    else:
        for i, a in enumerate(poly):
            for b in poly[i + 1:]:
                pts.append([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2])
    return [p for p in pts if _where(p, poly) != 'out']
