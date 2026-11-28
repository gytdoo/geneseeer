"""Cables: the kinds there are, and keeping drawn ones attached when the things they run between are moved.

A cable is a chain of points: the marker it starts from, then its route. When a marker moves, the
ends of cables that sat on it move with it, and the corner next to each moved end slides along its
own run so the stretch into the marker stays straight. The run gets longer or shorter; nothing else
changes. Stretches that were drawn freeform (not in one of the eight directions) are left alone.
"""
import math

from .geometry import MOST_POINTS

# The kinds of cable: (what it is filed as, what it is called, its color on the map until Settings → Appearance
# says otherwise, how its line is broken while it is not the one picked out, whether it is building wiring).
# Building wiring runs from a wall jack to a port on a patch panel (or a phone block) and is patched on from
# there; a jack of any other kind runs straight to a device, the way an HDMI plate runs to a projector.
# A device's place on the network is always a network cable; the other kinds are for what else is plugged into it.
KINDS = [
    ('network', 'Network', '#1d4ed8', '2 5', True),
    ('phone', 'Phone line', '#9f1239', '7 4', True),
    ('hdmi', 'HDMI', '#7c3aed', '9 3 2 3', False),
    ('displayport', 'DisplayPort', '#0e7490', '9 3 2 3', False),
    ('vga', 'VGA', '#c2410c', '9 3 2 3', False),
    ('usb', 'USB', '#475569', '9 3 2 3', False),
    ('audio', 'Audio', '#15803d', '9 3 2 3', False),
    ('coax', 'Coax', '#713f12', '9 3 2 3', False),
    ('other', 'Other', '#6b7280', '9 3 2 3', False),
]
NAMES = {key: label for key, label, *_ in KINDS}
TO_PANEL = {key for key, *_, to_panel in KINDS if to_panel}

EPS = 0.01


def straight(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    return abs(dx) < EPS or abs(dy) < EPS or abs(abs(dx) - abs(dy)) < EPS


def same(a, b):
    return abs(a[0] - b[0]) < EPS and abs(a[1] - b[1]) < EPS


def refit(old, new, anchors):
    """old and new are the same chain before and after some points moved; returns new with its corners adjusted.

    anchors: positions of markers, which must not be slid (a cable passing through a jack stays on it).
    """
    pts = [tuple(p) for p in new]
    moved = [k for k in range(len(pts)) if not same(old[k], new[k])]
    pinned = lambda i: i in moved or i == 0 or any(same(pts[i], a) for a in anchors)
    elbows = []
    for k in moved:
        for step in (-1, 1):
            n = k + step
            if not 0 <= n < len(pts) or n in moved:
                continue
            if not straight(old[k], old[n]) or straight(pts[k], pts[n]):
                continue                    # was freeform, or still straight: nothing to do
            m = n + step
            if pinned(n) or (0 <= m < len(pts) and not straight(pts[m], pts[n])):
                elbows.append((max(k, n), k, n))            # cannot slide it: add a corner instead
            elif not 0 <= m < len(pts):
                pts[n] = (pts[n][0] + new[k][0] - old[k][0], pts[n][1] + new[k][1] - old[k][1])   # a loose end follows
            else:
                (mx, my), (nx, ny), (kx, ky) = pts[m], pts[n], pts[k]
                if abs(ny - my) < EPS:      # the run beyond is level: slide along it to sit under/over the marker
                    pts[n] = (kx, ny)
                elif abs(nx - mx) < EPS:    # upright
                    pts[n] = (nx, ky)
                else:                       # diagonal
                    pts[n] = (kx, my + math.copysign(abs(kx - mx), ny - my))
    for at, k, n in sorted(elbows, reverse=True):
        (kx, ky), (nx, ny) = pts[k], pts[n]
        if abs(old[k][1] - old[n][1]) < EPS:        # the stretch was level: keep it level, then turn in at the end
            corner = (kx, ny)
        elif abs(old[k][0] - old[n][0]) < EPS:      # upright: likewise
            corner = (nx, ky)
        else:
            corner = (kx, ny) if abs(nx - kx) >= abs(ny - ky) else (nx, ky)
        pts.insert(at, corner)
    out = [pts[0]]
    for p in pts[1:]:
        if not same(p, out[-1]):
            out.append(p)
    return out


def follow_move(floor, mover, old, new, only=None):
    """After mover went from old to new, fix every cable on the floor that touched it (only: follow_moves)."""
    follow_moves(floor, [(mover, old, new)], only)


def follow_moves(floor, moves, only=None):
    """follow_move for each of several moves, (mover, old, new), in turn, the floor read once. only: these routes
    alone, {kind: ids}, kind 'devices', 'jacks' or 'cables' (what a login was not sent, which its Save fits as they
    would be fitted for a login sent them: map_page.set_places)."""
    from .models import Cable, Device           # (the models are built on this module's list of kinds)
    devices = list(floor.devices.all())
    placed = devices + list(floor.drops.exclude(x=None))
    anchors = [(o.x, o.y) for o in placed]
    stands = {d.pk: d for d in devices}
    drawn = list(Cable.objects.filter(device__floor=floor).exclude(route=[]))
    kinds = {'Device': 'devices', 'Drop': 'jacks', 'Cable': 'cables'}
    for mover, old, new in moves:
        # What carries a drawn cable: devices and jacks, each from where it stands, and a device's other cables, from
        # where the device stands.
        owners = [(o, o, type(o) is type(mover) and o.pk == mover.pk) for o in placed]
        owners += [(c, stands[c.device_id], isinstance(mover, Device) and mover.pk == c.device_id) for c in drawn]
        for o, at, is_mover in owners:
            if not o.route or (only is not None and o.pk not in only[kinds[type(o).__name__]]):
                continue
            before = [old if is_mover else (at.x, at.y)] + [tuple(p) for p in o.route]
            after = [(at.x, at.y)] + [new if same(p, old) else tuple(p) for p in o.route]
            if all(same(a, b) for a, b in zip(before, after)):
                continue
            fitted = refit(before, after, anchors)[1:]
            if len(fitted) > MOST_POINTS:           # (fitting adds corners; a cable already at its limit has only its ends moved)
                fitted = after[1:]
            o.route = [list(p) for p in fitted]
            o.save(update_fields=['route'])
