"""Draw cables the way they are nearly always run: up into the ceiling, along the hallways, into the closet.

The floor is cut into one-foot squares. Hallway squares are cheap (cheapest a step off either wall, so a
cable keeps to the side of the hall it came in on), rooms are dear, and outside the building is not allowed,
so the cheapest path leaves the room by the shortest way, follows the halls and turns as few times as it can.
Paths only run level or upright.
"""
import heapq
import math
from array import array

from .models import Cable, Device, Drop, RoomType

HALL, EXIT, ROOM, TURN = 1.0, 2.0, 12.0, 6.0
NO = -1.0                   # what a square that cannot be crossed costs; and how far a square not yet reached is
STEPS = [(1, 0), (0, 1), (-1, 0), (0, -1)]
# How far outside the building something can stand and still have its cable drawn: a camera on an outside wall,
# an access point under a canopy. Its cable goes straight in through the wall and on from there. Anything
# farther out (a sign at the road, a camera on a pole) is reached underground, which is drawn by hand.
OUTSIDE = 10
BESIDE = 12                 # how near to each other, in feet, two things stand to be reached by one search (see plan)
# The most squares a floor's building may cover to have cables drawn on it: about 800 by 600 feet. Past that the
# search takes longer than anyone waits for a page (each closet on the floor is a search of every square). What
# is outdoors does not count: no cable crosses a parking lot or a field, however far out one is drawn.
MOST = 500_000


class Ceiling:
    def __init__(self, floor):
        roles = {key: kind.role for key, kind in RoomType.known().items()}         # which rooms are halls, entrances, outdoors
        rooms = sorted((r for r in floor.rooms.all() if roles.get(r.kind, '') != 'outdoor'), key=lambda r: -r.area())
        xs = [p[0] for r in rooms for p in r.points] or [0, 1]
        ys = [p[1] for r in rooms for p in r.points] or [0, 1]
        self.x0, self.y0 = math.floor(min(xs)), math.floor(min(ys))
        self.w, self.h = math.ceil(max(xs)) - self.x0, math.ceil(max(ys)) - self.y0
        if self.w * self.h > MOST:
            raise ValueError(f'This floor covers too large an area for cables to be drawn on it automatically ({self.w:,} by {self.h:,} feet). '
                             'Is a room drawn far from the rest? Otherwise, draw its cables with Draw.')
        # (Numbers in rows, not Python's own lists and dictionaries: a floor is tens of thousands of squares, and
        # each search below keeps two numbers for every square and heading.)
        self.cost = array('d', [NO]) * (self.w * self.h)
        for r in rooms:
            price = {'hallway': HALL, 'exit': EXIT}.get(roles.get(r.kind, ''), ROOM)
            rx, ry = [p[0] for p in r.points], [p[1] for p in r.points]
            for j in range(max(0, math.floor(min(ry)) - self.y0), min(self.h, math.ceil(max(ry)) - self.y0)):
                for i in range(max(0, math.floor(min(rx)) - self.x0), min(self.w, math.ceil(max(rx)) - self.x0)):
                    if r.contains(self.x0 + i + 0.5, self.y0 + j + 0.5):
                        self.cost[j * self.w + i] = price
        self._keep_to_the_side_of_halls()
        self.fields = {}

    def _keep_to_the_side_of_halls(self):
        """In a hall, a cable keeps to the side it came in on: cheapest a step off the wall, dearer down the middle."""
        w, h, cost = self.w, self.h, self.cost
        depth = array('i', [-1]) * len(cost)            # how many squares in from the wall: 0 for what is not hall
        edge = [c for c in range(len(cost)) if cost[c] != HALL]
        for c in edge:
            depth[c] = 0
        while edge:
            nxt = []
            for c in edge:
                i, j, inward = c % w, c // w, depth[c] + 1
                for di, dj in STEPS:
                    ni, nj = i + di, j + dj
                    n = nj * w + ni
                    if 0 <= ni < w and 0 <= nj < h and depth[n] < 0:
                        depth[n] = inward
                        nxt.append(n)
            edge = nxt
        for c, d in enumerate(depth):
            if d > 0:
                cost[c] = HALL + (0.4 if d == 1 else 0 if d == 2 else 0.25)

    def cell(self, x, y):
        i = min(self.w - 1, max(0, math.floor(x - self.x0)))
        j = min(self.h - 1, max(0, math.floor(y - self.y0)))
        return j * self.w + i

    def field(self, x, y):
        """Cheapest cost and next step toward (x, y) from every square and heading."""
        key = self.cell(x, y)
        if key not in self.fields:
            w, h, cost = self.w, self.h, self.cost
            best = array('d', [NO]) * (len(cost) * 4)           # for each square and heading: the cost from there (NO: not reached)
            nxt = array('i', [-1]) * (len(cost) * 4)            # and where to go next
            heap = [(0.0, key, d, -1) for d in range(4)]
            while heap:
                c, cell, d, came = heapq.heappop(heap)
                state = cell * 4 + d
                if best[state] >= 0:
                    continue
                best[state], nxt[state] = c, came
                for nd in (d, (d + 1) % 4, (d + 3) % 4):      # the search runs backward from the target
                    i, j = cell % w - STEPS[nd][0], cell // w - STEPS[nd][1]
                    n = j * w + i
                    if not (0 <= i < w and 0 <= j < h) or cost[n] < 0 or best[n * 4 + nd] >= 0:
                        continue
                    heapq.heappush(heap, (c + cost[n] + (TURN if nd != d else 0), n, nd, state))
            self.fields[key] = (best, nxt)
        return self.fields[key]

    def way_in(self, start, best):
        """Where a cable from start gets into the ceiling: (the square, the point it comes in at). That is the
        square it stands over; for something outside, the nearest square indoors straight across from it, if one
        is within OUTSIDE feet (the point is then just inside the wall). (None, None) if there is none."""
        reached = lambda cell: any(best[cell * 4 + d] >= 0 for d in range(4))
        i, j = math.floor(start[0] - self.x0), math.floor(start[1] - self.y0)
        if 0 <= i < self.w and 0 <= j < self.h and reached(j * self.w + i):
            return j * self.w + i, None
        for k in range(1, OUTSIDE + 1):
            for di, dj in STEPS:
                ni, nj = i + di * k, j + dj * k
                if 0 <= ni < self.w and 0 <= nj < self.h and reached(nj * self.w + ni):
                    middle = (self.x0 + ni + 0.5, self.y0 + nj + 0.5)
                    return nj * self.w + ni, (middle[0], start[1]) if di else (start[0], middle[1])
        # Nothing straight across (it stands off a corner of the building): the nearest square there is.
        near = [(math.hypot(ni - i, nj - j), nj * self.w + ni) for ni in range(max(0, i - OUTSIDE), min(self.w, i + OUTSIDE + 1))
                for nj in range(max(0, j - OUTSIDE), min(self.h, j + OUTSIDE + 1)) if reached(nj * self.w + ni)]
        if near and min(near)[0] <= OUTSIDE:
            cell = min(near)[1]
            return cell, (self.x0 + cell % self.w + 0.5, self.y0 + cell // self.w + 0.5)
        return None, None

    def price(self, start, end):
        best = self.field(*end)[0]
        cell, _ = self.way_in(start, best)
        return None if cell is None else min(best[cell * 4 + d] for d in range(4) if best[cell * 4 + d] >= 0)

    def path(self, start, end, toward=None):
        """Corner points from start to end, not including start; None when there is no way through. toward: a
        place in the same room as end that the way has been searched to already (see plan): the path is found
        to there, and its last steps turned to end."""
        best, nxt = self.field(*(toward or end))
        cell, door = self.way_in(start, best)
        if cell is None:
            return None
        if door:                # from outside: straight in through the wall, and on from there
            onward = self.path(door, end, toward)
            return [list(door)] + [p for p in onward if p != list(door)] if onward else None
        state = min((cell * 4 + d for d in range(4) if best[cell * 4 + d] >= 0), key=lambda s: best[s])
        cells = []
        while state != -1:
            if not cells or cells[-1] != state // 4:
                cells.append(state // 4)
            state = nxt[state]
        pts = [(self.x0 + c % self.w + 0.5, self.y0 + c // self.w + 0.5) for c in cells]
        corners = [pts[0]] + [b for a, b, c in zip(pts, pts[1:], pts[2:])
                              if (a[0] == b[0]) != (b[0] == c[0])] + ([pts[-1]] if len(pts) > 1 else [])
        return fit_ends(corners, start, end)


def fit_ends(corners, start, end):
    """Slide the first and last runs so they start and finish exactly on the two markers."""
    start, end = tuple(start), tuple(end)
    if len(corners) < 3:        # one straight run, or next door: go level, then upright
        mid = (end[0], start[1])
        return [list(p) for p in ([mid] if mid not in (start, end) else []) + [end]]
    pts = [list(p) for p in corners]
    level_first, level_last = pts[0][1] == pts[1][1], pts[-1][1] == pts[-2][1]
    pts[1][1 if level_first else 0] = start[1 if level_first else 0]
    pts[-2][1 if level_last else 0] = end[1 if level_last else 0]
    pts[-1] = list(end)
    out = []
    for p in pts[1:]:
        if not out or out[-1] != p:
            out.append(p)
    return out


def is_gear(device):
    return device.type.role in ('switch', 'panel')


def recorded_target(owner):
    """The panel, switch, device or jack this device, jack or cable is recorded as running to, if any."""
    if isinstance(owner, Cable):
        return owner.far
    if isinstance(owner, Device):
        if owner.drop_id and owner.drop.x is not None:
            return owner.drop
        drop = owner.drop if owner.drop_id else None
        port = owner.uplink()
    else:
        drop, port = owner, owner.switch_port
    return (drop.panel if drop and drop.panel_id else None) or (port.switch if port else None)


def stands(owner):
    """What a cable starts from: the device or jack itself, or the device one of its other cables is plugged into."""
    return owner.device if isinstance(owner, Cable) else owner


def survey(floor, owners):
    """What working the paths out needs, read in one go: the floor, its ceiling, its gear, and for each device,
    jack or cable where it stands and where it is recorded as going. Only the gear the login asking is shown
    (wiring.reachable) is worked with: a path to gear it is not shown, or from it, is not drawn, since the line
    would say where that gear stands. (After this the database is asked nothing more: see work_out.)"""
    from .wiring import reachable
    shown = set(reachable().filter(floor=floor).values_list('pk', flat=True))
    unseen = lambda thing: isinstance(thing, Device) and thing.floor_id == floor.id and thing.pk not in shown
    gear = [d for d in floor.devices.select_related('type') if d.pk in shown and is_gear(d)]
    asked = []
    for o in owners:
        at, target = stands(o), recorded_target(o)
        if not (unseen(at) or unseen(target)):
            asked.append((o, at, target))
    return floor.id, Ceiling(floor), gear, asked


def work_out(floor_id, ceiling, gear, asked):
    """A cable along the ceiling for each device, jack or cable that survey read: ([(which, its path)], counts of
    drawn, guessed, skipped). This is the long part (seconds, for every cable of a large floor), and it asks
    nothing of the database: whoever calls it holds nothing meanwhile that anyone else's save would wait for."""
    closets = [d for d in gear if d.type.role == 'panel'] or gear
    counts = {'drawn': 0, 'guessed': 0, 'skipped': 0}
    done, found = {}, []
    # Each place cables run to is a search of the whole floor, and a closet's panels and switches stand side by
    # side: the search to the first of them serves the others within a few steps of it, whose paths differ only
    # at the very end. (Gear at the two ends of one long room is two places.)
    aims = {}

    def aim(gear):
        if not (isinstance(gear, Device) and gear.room_id):
            return gear.x, gear.y
        spots = aims.setdefault(gear.room_id, [])
        beside = next((spot for spot in spots if abs(spot[0] - gear.x) <= BESIDE and abs(spot[1] - gear.y) <= BESIDE), None)
        if beside is None:
            beside = (gear.x, gear.y)
            spots.append(beside)
        return beside
    for o, at, target in asked:
        start = (at.x, at.y)
        own = isinstance(o, Cable) or (isinstance(o, Drop) and not o.to_panel)             # it has a path of its own, wherever it starts
        spot = (type(o), start, o.pk if own else getattr(o, 'kind', ''))
        if spot in done:                        # building wiring of one kind on one plate shares a path, counted once
            found.append((o, done[spot]))
            continue
        # Nothing recorded yet: building wiring is taken to the closet that is cheapest to reach. Anything else
        # runs to a device, and there is no guessing which.
        guessed = target is None and (isinstance(o, Device) or (isinstance(o, Drop) and o.to_panel))
        if guessed:
            priced = [(ceiling.price(start, aim(c)), c.pk, c) for c in closets if c.pk != getattr(o, 'pk', None) or not isinstance(o, Device)]
            priced = [p for p in priced if p[0] is not None]
            target = min(priced)[2] if priced else None
        if target is None or target.floor_id != floor_id or target.x is None:
            counts['skipped'] += 1
            continue
        end = (target.x, target.y)
        # A device is plugged into its jack by a patch cord, wherever the two stand. Anything else in the same
        # room goes straight there; one of a device's other cables to a jack in another room goes by the ceiling.
        near = (isinstance(target, Drop) and not isinstance(o, Cable)) or (at.room_id and at.room_id == target.room_id)
        if near and isinstance(o, Cable):
            route = [list(end)]                 # two things side by side (a player and its screen): one run, as the cable lies
        else:
            route = fit_ends([], start, end) if near else ceiling.path(start, end, aim(target))     # same room: level, then upright
        if not route:
            counts['skipped'] += 1
            continue
        done[spot] = route
        counts['guessed'] += guessed
        found.append((o, route))
        counts['drawn'] += 1
    return found, counts



def keep(found):
    """Write the paths that were worked out, each to the device, jack or cable it is for, if that still stands
    where it stood: between the reading and the writing someone else's save may have moved it, and it then keeps
    the cable it had."""
    for o, route in found:
        at = stands(o)
        where = {'device__x': at.x, 'device__y': at.y} if isinstance(o, Cable) else {'x': at.x, 'y': at.y}
        type(o).objects.filter(pk=o.pk, **where).update(route=route)


def missing(floor):
    """Everything on the floor that has a cable to draw and none drawn yet."""
    devices = [d for d in floor.devices.filter(connection='wired', route=[]).select_related(
        'type', 'drop__panel', 'drop__switch_port__switch', 'switch_port__switch') if not is_gear(d)]
    jacks = [j for j in floor.drops.exclude(x=None).filter(route=[]).select_related('panel', 'switch_port__switch') if j.to_panel or j.panel_id]
    others = [c for c in Cable.objects.filter(device__floor=floor, route=[]).select_related('device', 'to_device', 'to_jack')
              if c.far and c.far.x is not None]
    return devices + jacks + others
