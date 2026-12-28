"""Portals: the lines a track may cross, and which part of each is free.

Between two mesh edges a track turns about the vertex they share. Rays from
that vertex are portals too, so that the track has points to bend at.
"""
import math
from collections import defaultdict

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

from .config import RULES
from .sleeves import Sleeves, cross, pad_extra, plain_holes, slit_ends

STEP = math.radians(3.0)   # ray spacing about a turning vertex
CHORD = 0.01               # added to every clearance for the chord between rays


class Portal:
    """A line from A (a site or a turning vertex) to B, shared by the tracks
    that cross it, listed in order from A."""
    __slots__ = ('A', 'u', 'L', 'tracks', 'key')

    def __init__(self, key, A, B):
        self.key = key
        self.A = np.asarray(A, float)
        d = np.asarray(B, float) - self.A
        self.L = float(np.linalg.norm(d))
        self.u = d / self.L
        self.tracks = []          # band indices, from A outward


class Portals:
    """The sleeves of all bands as sequences of portals, with their positions."""

    def __init__(self, B, T):
        self.sleeves, self.B = Sleeves(B, T), B
        self.S, self.E = self.sleeves.sites, self.sleeves.mesh.edges
        self.bands = self.sleeves.bands
        self._allowed, self._free = {}, {}
        self.pad_points, self.corners = {}, {}
        self.build_portals()

    # -- obstacles: real copper of other nets and Edge.Cuts, grown
    def allowed(self, net, w, k, chord=CHORD):
        """Where the centre of a track of this net, width and clearance may run."""
        key = (net, round(w, 3), round(k, 3), chord)
        if key not in self._allowed:
            g = RULES.clearance + w / 2 + chord
            gp = (RULES.clearance if k >= RULES.clearance else RULES.pad_clearance_reduced) + w / 2 + chord
            reg = self.sleeves.free.buffer(-g, quad_segs=32)
            cu = defaultdict(list)        # beyond the clearance -> copper
            for p in self.B['pads']:
                if p['net'] != net and p.get('poly'):
                    cu[pad_extra(self.B, net, p)] += [Polygon(pl) for pl in p['poly']]
            holes = [Point(p['pos']).buffer(p['drill'] / 2, quad_segs=32)
                     for p in self.B['pads'] if p['npth']]
            for x, polys in sorted(cu.items()):
                reg = reg.difference(unary_union(polys).buffer(gp + x, quad_segs=32))
            reg = reg.difference(unary_union(holes).buffer(g, quad_segs=32))
            tips = slit_ends(self.B['edges'], self.sleeves.free) + plain_holes(self.B)
            reg = reg.difference(unary_union(tips).buffer(g + RULES.relief_clearance, quad_segs=32))
            self._allowed[key] = (reg, prep(reg))
        return self._allowed[key]

    def free_at(self, P, bi, w, k):
        """The free interval of portal P around band bi's crossing, at width w and clearance k."""
        b, pos = self.bands[bi], self.pos[(P.key, bi)]
        key = (P.key, b['net'], round(w, 3), round(k, 3))
        ivs = self._free.get(key)
        if ivs is None:
            reg, pr = self.allowed(b['net'], w, k)
            seg = LineString([P.A, P.A + P.L * P.u])
            ivs = []
            if pr.intersects(seg):
                g = reg.intersection(seg)
                for part in getattr(g, 'geoms', [g]):
                    if part.geom_type != 'LineString' or part.length < 1e-9:
                        continue
                    t = sorted(float((np.asarray(c) - P.A) @ P.u) for c in part.coords)
                    ivs.append((t[0], t[-1]))
            ivs.sort()
            self._free[key] = ivs
        if not ivs:
            return None
        for a, c in ivs:
            if a - 1e-6 <= pos <= c + 1e-6:
                return a, c
        return min(ivs, key=lambda ac: min(abs(ac[0] - pos), abs(ac[1] - pos)))

    # -- the sleeve of every band as a portal sequence
    def build_portals(self):
        S, E = self.S, self.E
        edge_portal = {}
        for k, lst in self.sleeves.on_edge.items():
            i, j = E[k]
            P = edge_portal[k] = Portal(('e', k), S[i].c, S[j].c)
            P.tracks = [bi for _, bi in lst]
        groups = defaultdict(list)        # (vertex, edge a, edge b) -> [({edge: rank}, bi)]
        eid = {frozenset(E[k]): k for k in range(len(E))}

        def other(k, v):
            """The far end of edge k from vertex v."""
            return S[E[k][1] if E[k][0] == v else E[k][0]].c

        def from_v(x, v):
            # the order about v, as distance from v of the crossing
            L = float(np.linalg.norm(S[E[x[0]][1]].c - S[E[x[0]][0]].c))
            return L * (x[1] if E[x[0]][0] == v else 1.0 - x[1])

        sidx = {id(s_): i for i, s_ in enumerate(S)}
        self.seq = []
        for bi, b in enumerate(self.bands):
            xs = sorted(b['x'], key=lambda x: x[2])
            ports = []
            for n, x in enumerate(xs):
                ports.append(edge_portal[x[0]])
                if n + 1 < len(xs):
                    k1, k2 = x[0], xs[n + 1][0]
                    sh = set(E[k1]) & set(E[k2])
                    if len(sh) == 1 and k1 != k2:
                        v = sh.pop()
                        ka, kb = min(k1, k2), max(k1, k2)
                        groups[(v, ka, kb)].append(({k1: from_v(x, v), k2: from_v(xs[n + 1], v)}, bi))
                        ports.append(('ray', v, ka, kb, k1, k2))
            # the run from a pad end to its first crossing turns about that
            # edge's vertex too, inside the triangle the pad's site closes
            for e in (0, 1):
                kind = b['ends'][e]
                if not xs or kind[0] != 'pad' or kind[1].kind == 'finger':
                    continue
                e0 = sidx.get(id(kind[1]))
                k1 = xs[0][0] if e == 0 else xs[-1][0]
                if e0 is None or e0 in E[k1]:
                    continue
                hit = LineString(b['pts']).intersection(LineString([S[E[k1][0]].c, S[E[k1][1]].c]))
                if hit.is_empty:
                    continue
                line = LineString(b['pts'])
                hp = (min if e == 0 else max)(shapely.get_coordinates(hit), key=lambda q: line.project(Point(q)))
                sp = line.project(Point(hp))
                far = np.asarray(line.interpolate(sp + (3.0 if e == 0 else -3.0)).coords[0])
                end = np.asarray(b['p0'] if e == 0 else b['p1'], float)
                turn = cross(hp - end, far - hp)
                # the vertex on the inside of the turn is the one wrapped
                v = max(E[k1], key=lambda q: turn * cross(hp - end, S[q].c - hp))
                k0 = eid.get(frozenset((e0, v)))
                if k0 is None:
                    continue
                ka, kb = min(k0, k1), max(k0, k1)
                groups[(v, ka, kb)].append(({k1: from_v(xs[0] if e == 0 else xs[-1], v)}, bi))
                # only the rays between the crossing and the pad point it faces
                pend = np.asarray(self.sleeves.end_point(b, e, toward=hp), float) - S[v].c
                lim = math.atan2(pend[1], pend[0])
                if e == 0:
                    ports.insert(0, ('ray', v, ka, kb, k0, k1, lim, k1))
                else:
                    ports.append(('ray', v, ka, kb, k1, k0, lim, k1))
            self.seq.append(ports)
        # rays shared by each group, ordered as on an edge that all its tracks cross
        self.rays = {}
        for (v, ka, kb), mem in groups.items():
            ref = next((k for k in (ka, kb) if all(k in rank for rank, _ in mem)), None)
            assert ref is not None, f'tracks about site {v} share no edge'
            c = S[v].c
            oa = other(ka, v)
            ob = other(kb, v)
            a0 = math.atan2(*(oa - c)[::-1])
            sw = (math.atan2(*(ob - c)[::-1]) - a0 + math.pi) % (2 * math.pi) - math.pi
            rays = []
            g0 = math.ceil(min(a0, a0 + sw) / STEP + 1e-9)
            g1 = math.floor(max(a0, a0 + sw) / STEP - 1e-9)
            for g in range(g0, g1 + 1):
                th = g * STEP
                d = np.array([math.cos(th), math.sin(th)])
                # the ray reaches the triangle's third side
                M = np.array([d, oa - ob]).T
                try:
                    s_, _ = np.linalg.solve(M, oa - c)
                except np.linalg.LinAlgError:
                    continue
                if s_ <= 1e-6:
                    continue
                reach = 3.0 * max(np.linalg.norm(oa - c), np.linalg.norm(ob - c), s_)
                P = Portal(('r', v, g), c, c + reach * d)
                P.tracks = list(dict.fromkeys(bi for _, bi in sorted((rank[ref], bi) for rank, bi in mem)))
                rays.append((th, P))
            self.rays[(v, ka, kb)] = rays
        for bi, ports in enumerate(self.seq):
            out = []
            for p in ports:
                if isinstance(p, Portal):
                    out.append(p)
                    continue
                _, v, ka, kb, k1, k2 = p[:6]
                rays = self.rays[(v, ka, kb)]
                c = S[v].c
                a1 = math.atan2(*(other(k1, v) - c)[::-1])
                order = sorted(rays, key=lambda r: ((r[0] - a1 + math.pi) % (2 * math.pi) - math.pi) ** 2)
                if len(p) > 6:
                    kc = p[7]
                    ac = math.atan2(*(other(kc, v) - c)[::-1])
                    span = (p[6] - ac + math.pi) % (2 * math.pi) - math.pi
                    order = [r for r in order
                             if 0.0 <= ((r[0] - ac + math.pi) % (2 * math.pi) - math.pi) * np.sign(span) <= abs(span)]
                out += [P for _, P in order]
            self.seq[bi] = out
        used = defaultdict(set)
        for bi, ports in enumerate(self.seq):
            for P in ports:
                if P.key[0] == 'r':
                    used[P.key].add(bi)
        for rays in self.rays.values():
            for _, P in rays:
                P.tracks = [bi for bi in P.tracks if bi in used[P.key]]

    def init_positions(self):
        """Edge crossings where the topology put them; a ray crossing at the
        distance from its vertex interpolated by angle between the two edge
        crossings on either side."""
        self.pos = {}
        for bi, b in enumerate(self.bands):
            xt = {x[0]: x[1] for x in b['x']}
            seq = self.seq[bi]
            for P in seq:
                if P.key[0] == 'e':
                    self.pos[(P.key, bi)] = xt[P.key[1]] * P.L
            n = 0
            while n < len(seq):
                if seq[n].key[0] != 'r':
                    n += 1
                    continue
                m = n
                while m < len(seq) and seq[m].key[0] == 'r':
                    m += 1
                v = self.S[seq[n].key[1]].c
                pa = seq[n - 1].A + self.pos[(seq[n - 1].key, bi)] * seq[n - 1].u if n > 0 else None
                pb = seq[m].A + self.pos[(seq[m].key, bi)] * seq[m].u if m < len(seq) else None
                # a run of rays at a pad end starts on the pad, facing the run
                if pa is None:
                    pa = np.asarray(self.sleeves.end_point(b, 0, toward=pb), float)
                if pb is None:
                    pb = np.asarray(self.sleeves.end_point(b, 1, toward=pa), float)
                ra, rb = np.linalg.norm(pa - v), np.linalg.norm(pb - v)
                aa = math.atan2(*(pa - v)[::-1])
                ab = math.atan2(*(pb - v)[::-1])
                span = (ab - aa + math.pi) % (2 * math.pi) - math.pi
                for P in seq[n:m]:
                    # on the chord between the two edge crossings, so the
                    # start is the topology's own straight-line drawing
                    d = pb - pa
                    den = cross(P.u, d)
                    s_ = cross(pa - P.A, d) / den if abs(den) > 1e-12 else -1.0
                    if 0.0 < s_ < P.L:
                        self.pos[(P.key, bi)] = s_
                        continue
                    th = math.atan2(*P.u[::-1])
                    f = 0.5 if abs(span) < 1e-9 else ((th - aa + math.pi) % (2 * math.pi) - math.pi) / span
                    f = min(max(f, 0.0), 1.0)
                    self.pos[(P.key, bi)] = (1 - f) * ra + f * rb
                n = m
