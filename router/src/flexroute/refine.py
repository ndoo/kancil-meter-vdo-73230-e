"""Choice between topologies by the shape they pull taut to.

The search measures a route along the middles of the mesh edges it crosses,
which says little about its bends and about which tracks end up side by side.
Here every crossing slides along its edge, tracks keep their pitch, and one
linear program finds the shortest such shape. Its cost follows the
preferences: length, plus turning, less what bundling is worth."""
import copy
import math

import numpy as np
import shapely
from scipy.optimize import linprog
from scipy.sparse import coo_matrix
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points

from .config import RULES
from .graph import chains

DIRS = np.array([[math.cos(a), math.sin(a)] for a in 2 * math.pi * np.arange(16) / 16])
FAN = np.radians(np.arange(-12, 13, 3))   # length directions about each step's own heading
KINK = 1.5                       # bends that move a track less than this are not counted
FAVOUR = (0.0, 0.35, 0.7)        # bundling discounts tried when a net is routed again
GAIN = 2.0                       # smallest improvement worth a change; equally short shapes differ by less


class Taut:
    """The taut shape of the routes of a search.Negotiation."""

    def __init__(self, n):
        self.n, self.sk = n, n.sk
        self.spans = {k: self._span(k) for k, o in enumerate(self.sk.order) if o}
        self.at = {x: (k, i) for k, o in enumerate(self.sk.order) for i, x in enumerate(o)}
        self.var = {x: i for i, x in enumerate(self.at)}
        self._solve()

    def _span(self, k):
        """(start, direction, first and last position of a track's centre) on mesh edge k."""
        a, b = (self.sk.sites[v] for v in self.sk.mesh.edges[k])
        L = float(np.linalg.norm(b.c - a.c))
        m = RULES.clearance + RULES.width / 2
        o = self.sk.order[k]
        p = a.rho + m + self.sk.end_extra(self.sk.xs[o[0]][1], a)
        q = L - b.rho - m - self.sk.end_extra(self.sk.xs[o[-1]][1], b)
        if q < p:
            p = q = (p + q) / 2 if 0 < (p + q) / 2 < L else L / 2
        return a.c, (b.c - a.c) / L, p, q

    def _pitches(self, o, full):
        """Least distance between neighbours on an edge, in units of full; 0 within a net."""
        nets = [self.sk.xs[x][1] for x in o]
        return [1.0 + RULES.extra(a, b) / full if a != b else 0.0 for a, b in zip(nets, nets[1:])]

    def _end(self, nd, other):
        """(variable or -1, base point, direction) of a node."""
        sk = self.sk
        if nd[0] == 'x':
            a, u, _, _ = self.spans[self.at[nd[1]][0]]
            return self.var[nd[1]], a, u
        s = sk.by_pad[nd[1]]
        p = s.c
        if s.kind != 'finger':
            copper = self.n.copper(nd[1])
            if not copper.is_empty:
                near = sk.mid(self.at[other[1]][0]) if other[0] == 'x' else sk.by_pad[other[1]].c
                q = nearest_points(copper, Point(near))[0]
                p = np.array([q.x, q.y])
        return -1, p, np.zeros(2)

    def _solve(self):
        sk, N, t = self.sk, len(self.var), None
        steps = [(a, b) for _, conns in sorted(self.n.routed.items()) for out, _ in conns for a, b in zip(out, out[1:])]
        ends = [(self._end(a, b), self._end(b, a)) for a, b in steps]
        r, c, v, rhs = [], [], [], []

        def le(terms, b):
            for j, q in terms:
                r.append(len(rhs))
                c.append(j)
                v.append(q)
            rhs.append(b)

        def lengths(dirs):
            for s, ((i, a, ua), (j, b, ub)) in enumerate(ends):
                for d in dirs[s]:
                    terms = [(N + s, -1.0)]
                    if j >= 0:
                        terms.append((j, float(ub @ d)))
                    if i >= 0:
                        terms.append((i, -float(ua @ d)))
                    le(terms, float((a - b) @ d))
        lengths([DIRS] * len(ends))
        bounds = [None] * N
        for k, (_, _, p, q) in self.spans.items():
            o = sk.order[k]
            full = RULES.width + RULES.clearance
            units = self._pitches(o, full)
            pitch = min(full, (q - p) / sum(units)) if any(units) else full
            for x in o:
                bounds[self.var[x]] = (p, q)
            for a, b, f in zip(o, o[1:], units):
                le([(self.var[a], 1.0), (self.var[b], -1.0)], -pitch * f * (1 - 1e-6))
        M = len(steps)
        # sixteen directions leave many shapes equally short; the second pass tells them apart
        for fine in (False, True):
            if fine:
                X = [[p + (t[q] if q >= 0 else 0.0) * u for q, p, u in e] for e in ends]
                h = np.array([math.atan2(*(b - a)[::-1]) for a, b in X])[:, None] + FAN
                lengths(np.stack([np.cos(h), np.sin(h)], axis=2))
            A = coo_matrix((v, (r, c)), shape=(len(rhs), N + M)).tocsr()
            for method in ('highs-ds', 'highs-ipm'):      # the second where the first gives up
                res = linprog([0.0] * N + [1.0] * M, A_ub=A, b_ub=rhs, bounds=bounds + [(0, None)] * M, method=method)
                if not res.status:
                    break
            else:
                raise RuntimeError(f'taut shape: {res.message}')
            t = res.x[:N]
        self.pos = {x: self.spans[self.at[x][0]][0] + t[i] * self.spans[self.at[x][0]][1]
                    for x, i in self.var.items()}
        landing = {}                 # (pad node, next node) -> where that track ends
        for (a, b), (p, q) in zip(steps, ends):
            landing[a, b], landing[b, a] = p[1], q[1]
        nodes = list(dict.fromkeys(nd for step in steps for nd in step))
        ids = {nd: i for i, nd in enumerate(nodes)}
        self.paths = []              # (net, nodes, points) of every stretch between pads and forks
        for c in chains(len(nodes), [(ids[a], ids[b]) for a, b in steps], [nd[0] == 'p' for nd in nodes]):
            out = [nodes[i] for i in c]
            P = [self.pos.get(nd[1]) for nd in out]
            for i, k in ((0, 1), (-1, -2)):
                if out[i][0] == 'p':
                    P[i] = landing[out[i], out[k]]
            net = next((sk.xs[nd[1]][1] for nd in out if nd[0] == 'x'), None) or sk.pads[out[0][1]]['net']
            self.paths.append((net, out, np.array(P)))

    def _beside(self, x):
        """{other net next to a crossing: 1 when one clearance away, falling to 0 at bundle_reach}"""
        k, i = self.at[x]
        o, xs, out = self.sk.order[k], self.sk.xs, {}
        for y in o[max(i - 1, 0):i] + o[i + 1:i + 2]:
            gap = float(np.linalg.norm(self.pos[y] - self.pos[x])) - RULES.width - RULES.clearance - \
                RULES.extra(xs[x][1], xs[y][1])
            if xs[y][1] != xs[x][1] and gap < RULES.bundle_reach:
                out[xs[y][1]] = max(out.get(xs[y][1], 0.0), 1.0 - max(gap, 0.0) / max(RULES.bundle_reach, 1e-9))
        return out

    def measure(self):
        """(length, bundled length, turning in radians)"""
        length = bundled = turn = 0.0
        forks = {}                   # fork -> headings of its branches
        for _, out, P in self.paths:
            d = np.linalg.norm(np.diff(P, axis=0), axis=1)
            length += float(d.sum())
            near = [self._beside(nd[1]) if nd[0] == 'x' else {} for nd in out]
            run = credit = 0.0
            for i, l in enumerate([float(q) for q in d] + [0.0]):
                shared = [min(near[i][m], near[i + 1][m]) for m in near[i] if m in near[i + 1]] if i < len(d) else []
                if shared:
                    run += l
                    credit += l * max(shared)
                    continue
                bundled += credit if run >= RULES.bundle_min else 0.0
                run = credit = 0.0
            # a landing point is only settled by the placement, so bends are measured towards the pad's centre
            Q = P.copy()
            for i in (0, -1):
                if out[i][0] == 'p':
                    Q[i] = self.sk.by_pad[out[i][1]].c
            t, first, last = bends(Q)
            turn += t
            for nd, h in ((out[0], first), (out[-1], last + math.pi)):
                if nd[0] == 'x':
                    forks.setdefault(nd, []).append(h)
        for hs in forks.values():    # the straightest pair runs through, the others meet it
            turn += min((math.pi - abs(wrap(a - b)) for i, a in enumerate(hs) for b in hs[:i]), default=0.0)
        return length, bundled, turn

    def cost(self):
        length, bundled, turn = self.measure()
        return length - RULES.bundle_weight * bundled + RULES.turn_weight * turn


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def bends(P):
    """(sum of a path's bends in radians without its small kinks, first heading, last heading)"""
    d = np.diff(np.array(LineString(P).simplify(KINK).coords), axis=0)
    a = np.arctan2(d[:, 1], d[:, 0])[np.linalg.norm(d, axis=1) > 1e-6]
    if not len(a):
        return 0.0, 0.0, 0.0
    return float(np.abs(wrap(np.diff(a))).sum()), float(a[0]), float(a[-1])


def pad_copper(B, pad):
    return shapely.union_all([Polygon(q) for p in B['pads'] if (p['ref'], p['num']) == pad
                              for q in p.get('poly', [])])


def layout(n):
    """What tells two topologies apart: the order on every edge and the route of every net."""
    sk = n.sk
    return (tuple(tuple(sk.xs[x][1] for x in o) for o in sk.order),
            tuple((net, tuple(tuple(sk.xs[q[1]][0] if q[0] == 'x' else q[1] for q in out) for out, _ in conns))
                  for net, conns in sorted(n.routed.items())))


def load(n, state):
    order, n.routed = copy.deepcopy(state[0]), dict(state[1])
    n._restore(order)


def refine(n, passes=4):
    """Route one net at a time again, keeping for each the change that costs
    least. Returns the cost of the result."""
    costs = {}                       # layout -> cost, None if it has a crossing
    n.sk.hist[:] = 0                 # the price of contested ground ends with the negotiation

    def price():
        key = layout(n)
        if key not in costs:
            costs[key] = None if n.conflicts()[0] else Taut(n).cost()
        return costs[key]
    cost = price()
    for _ in range(passes):
        before = cost
        for net in n.order:
            state, best = (n._state(), n.routed), None
            # the pad a net grows from decides where it can fork
            pads = n.nets[net] if len(n.nets[net]) > 2 else []
            for favour, first in [(f, None) for f in FAVOUR] + [(FAVOUR[1], p) for p in pads]:
                load(n, state)
                n.sk.remove_net(net)
                n.sk.favour = favour
                n.routed[net], fails = n.route_cheapest(net, first=first)
                n.sk.favour = 0.0
                c = None if fails else price()
                if c is not None and c < cost - GAIN and (best is None or c < best[0]):
                    best = c, (n._state(), n.routed)
            if best:
                cost, state = best
            load(n, state)
        if before - cost < 2 * GAIN:
            break
    return cost
