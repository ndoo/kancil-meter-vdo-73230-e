"""Round the inside corners where tracks fork and where they meet a pad.

Each corner gets a fillet of the largest radius that keeps the clearance.
"""
import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .config import RULES
from .sleeves import build_sites

REACH = 9.0         # track length around a fork that shapes its fillets
OVERLAP = 0.2       # how far a fillet reaches into the tracks beside it


def radii():
    step = 0.25
    n = int((RULES.fillet_max - RULES.fillet_min) / step + 1e-6)
    return [RULES.fillet_max - step * i for i in range(n + 1)]


def line(e):
    if e[0] == 'L':
        return LineString(e[1:3])
    c, r, a, s = e[1:5]
    n = max(2, math.ceil(abs(s) * math.sqrt(r / 0.008)))
    return LineString([(c[0] + r * math.cos(a + s * i / n), c[1] + r * math.sin(a + s * i / n)) for i in range(n + 1)])


def parts(g):
    return [q for q in getattr(g, 'geoms', [g]) if q.area > 0]


def fillets(solid, wanted, clear):
    """(radius, shape) for each inside corner of solid, the largest that is clear."""
    done = []
    for r in radii():
        for g in parts(solid.buffer(r, 64).buffer(-r, 64).difference(solid.buffer(1e-4))):
            if g.area > 0.008 and wanted(g) and clear(g) and not any(g.distance(h) < 0.05 for _, h in done):
                done.append((r, g))
    return done


def seated(g, solid, room):
    """The fillet with an overlap into the copper beside it."""
    q = (g.buffer(OVERLAP).intersection(solid.union(g.buffer(1e-3))).intersection(room)
         .buffer(-0.01).buffer(0.01).simplify(0.001))
    return max(parts(q), key=lambda x: x.area)


def corner_fillets(B, layout):
    """[(net, polygon)] for every inside corner at a fork or pad that has room."""
    free = build_sites(B)[2]
    inside, room = free.buffer(-RULES.clearance).buffer(1e-3), free.buffer(-RULES.clearance - 0.001)
    pads = [(p['net'], unary_union([Polygon(q) for q in p['poly']]), p['role'])
            for p in B['pads'] if p.get('poly') and not p['npth']]
    tracks = [(b['net'], [(line(e), w) for e, w in zip(b['els'], b['w'])]) for b in layout['bands']]
    copper = [(n, unary_union([l.buffer(w / 2) for l, w in t])) for n, t in tracks] + [p[:2] for p in pads]
    shapes, count = [], [0, 0]

    def clear_of(net, at):
        other = {}        # clearance -> copper
        for n, g in copper:
            if n != net and g.distance(at) < REACH + 4:
                other.setdefault(RULES.clearance + RULES.extra(net, n), []).append(g)
        other = {k: unary_union(v) for k, v in other.items()}
        return lambda g: all(g.distance(o) >= k for k, o in other.items()) and inside.contains(g)

    for i, (net, t) in enumerate(tracks):
        for end in (t[0][0].coords[0], t[-1][0].coords[-1]):
            p = Point(end)
            if any(n == net and g.distance(p) < 1e-3 for n, g, _ in pads):
                continue
            hosts = [j for j, (n, u) in enumerate(tracks)
                     if j != i and n == net and min(l.distance(p) for l, _ in u) < 0.02]
            if not hosts:
                if not any(n == net and g.distance(p) < 0.5 for n, g, _ in pads):
                    print('loose end', net, [round(v, 1) for v in end])
                continue
            solid = unary_union([l.buffer(w / 2) for j in (i, *hosts) for l, w in tracks[j][1]
                                 if l.distance(p) < REACH]).intersection(p.buffer(REACH))
            done = fillets(solid, lambda g: g.area > 0.05 and g.distance(p) < 3, clear_of(net, p))
            shapes += [(net, seated(g, solid, room)) for _, g in done]
            count[0] += 1
    at_forks = list(shapes)
    for net, pad, role in pads:
        if role == 'edge_connector':
            continue
        near = pad.buffer(REACH - 3)
        run = unary_union([l.buffer(w / 2) for n, t in tracks if n == net and min(l.distance(pad) for l, _ in t) < 0.5
                           for l, w in t if l.distance(pad) < REACH - 3])
        run = unary_union([run, *(g for n, g in at_forks
                                  if n == net and g.distance(pad) < REACH - 3)]).intersection(near)
        if run.is_empty:
            continue
        solid = pad.union(run)
        done = fillets(solid, lambda g: g.distance(pad) < 1.5 and g.distance(run) < 1e-3, clear_of(net, pad))
        shapes += [(net, seated(g, solid, room)) for _, g in done]
        count[1] += bool(done)
    print(f'{count[0]} forks and {count[1]} pads, {len(shapes)} fillets')
    return [(net, list(g.exterior.coords)[:-1]) for net, g in shapes]
