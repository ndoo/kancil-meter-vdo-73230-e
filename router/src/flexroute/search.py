"""Topology search: which way each net passes every obstacle.

Every mesh edge holds the ordered list of tracks that cross it, and every
triangle the chords that tracks draw through it. A connection is routed by
Dijkstra over (edge, slot) states; a step through a triangle is allowed only
if its chord crosses no chord already there, so the result is planar by
construction. An edge admits a track only if the tracks crossing it fit between
its sites' keep-outs at the narrowest neck; a step that forces tracks below
their width costs length, so a detour is preferred to a neck. A net grows as a
tree: each pad joins the net's copper at a pad or next to one of its crossings.
"""
import copy
import math
import os
import random
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import shapely
from shapely.geometry import Point, Polygon

from .sleeves import TAU, Mesh, build_sites
from .config import RULES
from .refine import pad_copper, refine

CROSS = 500.0      # soft mode: cost of crossing another net's track
PRES0, PRES_MULT = 5.0, 1.4            # price of a crossing, first round and growth
FLIP_PRES, FLIP_RATIO = 5.0, 1.3
HIST = 0.5         # length factor added to a contested triangle's edges
NECK = 3.0         # length factor added per unit of width lost along a step


class SearchError(RuntimeError):
    pass


class Sketch:

    def __init__(self, B):
        self.B = B
        self.sites, self.by_pad, self.free = build_sites(B)
        self.mesh = Mesh(self.sites)
        self.mesh.shadow_sites(self.sites)
        S, M = self.sites, self.mesh
        self.eid = {e: k for k, e in enumerate(M.edges)}
        assert all(i < j for i, j in M.edges)
        self._ccw = {}
        self.tris = M.tri.simplices
        self.etri = defaultdict(list)
        for t, (a, b, c) in enumerate(self.tris):
            for i, j in ((a, b), (b, c), (c, a)):
                self.etri[self.eid[(min(i, j), max(i, j))]].append(t)
        self.blocked = [not self.free.contains(Point(S[a].c / 3 + S[b].c / 3 + S[c].c / 3))
                        for a, b, c in self.tris]
        self.order = [[] for _ in M.edges]      # crossing ids, from edges[k][0] to [1]
        self.chords = defaultdict(list)          # triangle -> [(end, end, net)]
        self.xs = {}                              # crossing id -> (edge, net, cap)
        self.nx = 0
        self.pads = {(p['ref'], p['num']): p for p in B['pads'] if not p['npth']}
        self.soft = None
        self.hist = np.zeros(len(self.mesh.edges))
        self.thist = np.zeros(len(self.tris))
        self.pres = CROSS
        self.favour = 0.0                         # length factor saved beside another track
        self._pdist = {}
        # cutout contacts, numbered from 1; 0 stands for any other pad
        self.contact = {(s.ref, num): i for i, (s, num) in enumerate(
            ((s, num) for s in self.sites if s.kind == 'cutout' for num in sorted(s.span)), 1)}
        self.voff = self._contact_offsets()

    def _contact_offsets(self):
        """[contact, triangle]: how far a track end on a cutout contact lies past
        the cutout's vertex along the triangle's boundary. Two tracks that reach
        both contacts of a cutout through one triangle cross if they are in the
        wrong order."""
        out = np.zeros((len(self.contact) + 1, len(self.tris)))
        for s in self.sites:
            if s.kind != 'cutout':
                continue
            for t in np.nonzero((self.tris == s.id).any(axis=1))[0]:
                o = np.mean([self.sites[v].c for v in self.tris[t] if v != s.id], axis=0) - s.c
                mid = math.atan2(o[1], o[0])
                for num, (lo, hi, _) in s.span.items():
                    # the boundary runs clockwise about its own vertex
                    turn = ((lo + hi) / 2 - mid + math.pi) % TAU - math.pi
                    out[self.contact[(s.ref, num)], t] = -1e-4 * turn
        return out

    def end_at(self, pad):
        return 'v', self.by_pad[pad].id, self.contact.get(pad, 0)

    # -- geometry helpers
    def avail(self, k, own=(), net=None):
        i, j = self.mesh.edges[k]
        si, sj = self.sites[i], self.sites[j]

        def keep(s, o):
            if s.id not in own:
                return s.rho_to(o)
            return s.rho_to(o, net, sector=False) if s.kind == 'cutout' and net in s.rdir_own else s.rho_own
        m = RULES.clearance + RULES.width / 2
        di, _, dj, _ = self.mesh.end_span(self.sites, k, keep, m)
        return float(np.linalg.norm(si.c - sj.c)) - di - dj + 2 * (m - RULES.clearance)

    def mid(self, k):
        i, j = self.mesh.edges[k]
        a, b = self.sites[i], self.sites[j]
        L = float(np.linalg.norm(b.c - a.c))
        u = (b.c - a.c) / L
        p, q = a.c + (a.rho + RULES.clearance) * u, b.c - (b.rho + RULES.clearance) * u
        return (p + q) / 2 if (q - p) @ u > 0 else (a.c + b.c) / 2

    def ccw(self, t):
        c = self._ccw.get(t)
        if c is None:
            a, b, c_ = self.tris[t]
            P = self.sites
            u, v = P[b].c - P[a].c, P[c_].c - P[a].c
            if u[0] * v[1] - u[1] * v[0] < 0:
                b, c_ = c_, b
            vs = (a, b, c_)
            side = {}
            for m in range(3):
                i, j = vs[m], vs[(m + 1) % 3]
                side[self.eid[(min(i, j), max(i, j))]] = (m, i > j)
            c = self._ccw[t] = (vs, side)
        return c

    def perim(self, t, end, ins=None):
        """Position of a chord end on triangle t's boundary, in [0, 3)."""
        vs, side = self.ccw(t)
        if end[0] == 'v':
            return vs.index(end[1]) + self.voff[end[2], t]
        if end[0] == 'x':
            k = self.xs[end[1]][0]
            idx = self.order[k].index(end[1])
            n = len(self.order[k])
            if ins and k in ins:
                frac = ((idx + 1) if idx < ins[k] else (idx + 2)) / (n + 2)
            else:
                frac = (idx + 1) / (n + 1)
        else:                                  # ('n', k, s): new crossing at slot s
            k, s = end[1], end[2]
            n = len(self.order[k])
            frac = (s + 1) / (n + 2)
        m, rev = side[k]
        return m + (1 - frac if rev else frac)

    def remove_net(self, net):
        gone = {x for x, v in self.xs.items() if v[1] == net}
        for k in {self.xs[x][0] for x in gone}:
            self.order[k] = [x for x in self.order[k] if x not in gone]
        for t in list(self.chords):
            self.chords[t] = [c for c in self.chords[t] if c[2] != net]
        for x in gone:
            del self.xs[x]

    def pad_dist(self, pad):
        """Distance from every edge's middle to where a track may end on pad:
        the nearest copper of a cutout contact or ring, else the centre."""
        if pad not in self._pdist:
            s = self.by_pad[pad]
            mid = np.array([self.mid(k) for k in range(len(self.mesh.edges))])
            polys = [Polygon(pl) for p in self.B['pads'] if (p.get('ref'), str(p.get('num'))) == (pad[0], str(pad[1]))
                     for pl in p.get('poly', [])]
            if s.kind == 'finger' or not polys or any(p.get('drill') and not p['npth'] and p.get('ref') == pad[0]
                                                      for p in self.B['pads']):
                self._pdist[pad] = np.linalg.norm(mid - s.c, axis=1)
            else:
                self._pdist[pad] = shapely.distance(shapely.union_all(polys), shapely.points(mid))
        return self._pdist[pad]

    @staticmethod
    def end_extra(net, site):
        """RULES.extra between a net's track and the copper of a site."""
        nets = site.net if isinstance(site.net, set) else {site.net} - {None}
        return max((RULES.extra(net, n) for n in nets), default=0.0) if RULES.extra_max else 0.0

    def _extras(self, net, base):
        """Room that nets with a larger clearance take on every edge: with a
        track of net added at each slot, and without it."""
        slots, now = np.zeros(int(base[-1]) // 2), np.zeros(len(self.order))
        if not RULES.extra_max:
            return slots, now
        at = {}

        def end(n, v):
            if (n, v) not in at:
                at[n, v] = self.end_extra(n, self.sites[v])
            return at[n, v]
        for k, ((i, j), o) in enumerate(zip(self.mesh.edges, self.order)):
            row, b = [self.xs[x][1] for x in o], int(base[k]) // 2
            if row:
                between = [RULES.extra(p, q) for p, q in zip(row, row[1:])]
                now[k] = end(row[0], i) + sum(between) + end(row[-1], j)
            for s in range(len(row) + 1):
                left = RULES.extra(row[s - 1], net) if s else end(net, i)
                right = RULES.extra(net, row[s]) if s < len(row) else end(net, j)
                gone = 0.0
                if row:
                    gone = end(row[0], i) if s == 0 else end(row[-1], j) if s == len(row) else between[s - 1]
                slots[b + s] = now[k] - gone + left + right
        return slots, now

    def wedge_ok(self, t, v, pad):
        """A track meets a cutout contact inside its angular span and a finger
        along its axis."""
        s = self.sites[v]
        vs = list(self.tris[t])
        o = [self.sites[w].c - s.c for w in vs if w != v]
        a0, a1 = (math.atan2(d[1], d[0]) for d in o)
        if s.kind == 'cutout':
            lo, hi, _ = s.span[pad[1]]
            return self._overlap(lo + 0.15, hi - 0.15, a0, a1)
        if s.kind == 'finger':
            ax = math.atan2(s.axis[1], s.axis[0])
            return self._overlap(ax - math.pi / 4, ax + math.pi / 4, a0, a1)
        return True

    @classmethod
    def _overlap(cls, lo, hi, a0, a1):
        """Does the angular interval [lo, hi] meet the wedge between a0 and a1?"""
        w = (a1 - a0) % TAU
        if w > math.pi:
            a0, w = a1, TAU - w
        span = (hi - lo) % TAU
        return (a0 - lo) % TAU <= span or (lo - a0) % TAU <= w

    # -- routing
    def _static(self):
        if hasattr(self, '_st'):
            return self._st
        M, S = self.mesh, self.sites
        T, E = len(self.tris), len(M.edges)
        tri_v = np.empty((T, 3), np.int64)
        side_e = np.empty((T, 3), np.int64)
        side_rev = np.zeros((T, 3), np.bool_)
        tri_e_raw = np.empty((T, 3), np.int64)
        for t in range(T):
            vs, side = self.ccw(t)
            tri_v[t] = vs
            for k, (m, rev) in side.items():
                side_e[t, m], side_rev[t, m] = k, rev
            tri_e_raw[t] = self.tri_edges(t)
        etri = np.full((E, 2), -1, np.int64)
        for k, ts in self.etri.items():
            etri[k, :len(ts)] = ts
        av = np.empty((E, 4))
        for k, (i, j) in enumerate(M.edges):
            for q in range(4):
                av[k, q] = self.avail(k, tuple(v for v, b in ((i, 1), (j, 2)) if q & b))
        vedges = defaultdict(list)
        for k, (i, j) in enumerate(M.edges):
            vedges[i].append(k)
            vedges[j].append(k)
        vtri = defaultdict(list)
        for t in range(T):
            for v in self.tris[t]:
                vtri[int(v)].append(t)
        self._st = dict(
            tri_v=tri_v, tri_raw=np.asarray(self.tris, np.int64), tri_e_raw=tri_e_raw,
            side_rev=side_rev, side_e=side_e, etri=etri,
            edges=np.asarray(M.edges, np.int64), blocked=np.asarray(self.blocked, np.bool_),
            site_c=np.array([s.c for s in S]), emid=np.array([self.mid(k) for k in range(E)]),
            av=av, capvals=np.array(sorted({RULES.width, *RULES.widths})),
            fits_w=np.array([f[0] for f in RULES.fits]), fits_k=np.array([f[1] for f in RULES.fits]),
            vtri=vtri, vedges=vedges, av_net={}, wedge={}, netid={})
        return self._st

    def _wedge(self, t, v, pad):
        st = self._static()
        key = (t, v, pad)
        r = st['wedge'].get(key)
        if r is None:
            r = st['wedge'][key] = self.wedge_ok(t, v, pad)
        return r

    def route(self, net, cap, src, targets, joins):
        """Cheapest route from src: (site, pad key) to targets: {site: pad key} or joins:
        crossing ids of the net. In soft mode crossing other nets costs self.pres."""
        from .search_nb import route as route_nb
        st = self._static()
        sv, spad = src
        T, E = len(self.tris), len(self.mesh.edges)
        n_order = np.array([len(o) for o in self.order], np.int64)
        base = np.zeros(E + 1, np.int64)
        base[1:] = np.cumsum(2 * (n_order + 1))
        xidx = {}
        for k, o in enumerate(self.order):
            for i, x in enumerate(o):
                xidx[x] = (k, i)
        nid = st['netid']
        ends, nets_, ptr = [], [], np.zeros(T + 1, np.int64)
        for t in range(T):
            ch = self.chords.get(t, ())
            ptr[t + 1] = ptr[t] + len(ch)
            for e1, e2, n in ch:
                row = []
                for e in (e1, e2):
                    row += [0, e[1], e[2]] if e[0] == 'v' else [1, *xidx[e[1]]]
                ends.append(row)
                nets_.append(nid.setdefault(n, len(nid)))
        ch_end = np.array(ends, np.int64).reshape(-1, 6)
        ch_net = np.array(nets_, np.int64)
        beside = np.full((int(base[-1]) // 2, 2), -1, np.int64)
        for k, o in enumerate(self.order):
            row = [nid.setdefault(self.xs[x][1], len(nid)) for x in o]
            b0 = int(base[k]) // 2
            beside[b0 + 1:b0 + 1 + len(row), 0] = row
            beside[b0:b0 + len(row), 1] = row
        extra_slot, extra_now = self._extras(net, base)
        capvals = st['capvals']
        cnt = np.zeros((E, len(capvals)), np.int64)
        for x, (k, _, c) in self.xs.items():
            cnt[k, int(np.argmin(abs(capvals - c)))] += 1
        av = st['av_net'].get(net)
        if av is None:
            av = st['av'].copy()
            for v, sv_ in enumerate(self.sites):
                if sv_.kind == 'cutout' and net in sv_.rdir_own:
                    for k in st['vedges'][v]:
                        i, j = self.mesh.edges[k]
                        for q in range(4):
                            own = tuple(w for w, bit in ((i, 1), (j, 2)) if q & bit)
                            av[k, q] = self.avail(k, own, net)
            st['av_net'][net] = av
        src_ok = np.zeros(T, np.bool_)
        for t in st['vtri'][int(sv)]:
            src_ok[t] = self._wedge(t, sv, spad)
        tgt_site = np.zeros(len(self.sites), np.int64)
        tgt_ok = np.zeros((T, 3), np.bool_)
        tgt_row = np.zeros(len(self.sites), np.int64)
        tgt_c = np.array([self.contact.get(pad, 0) for pad in targets.values()], np.int64)
        tgt_d = np.array([self.pad_dist(pad) for pad in targets.values()]).reshape(-1, E)
        for row, (v, pad) in enumerate(targets.items()):
            tgt_site[v], tgt_row[v] = 1, row
            for t in st['vtri'][int(v)]:
                m = list(self.tris[t]).index(v)
                tgt_ok[t, m] = self._wedge(t, v, pad)
        join_e = np.array([xidx[x][0] for x in joins], np.int64)
        join_i = np.array([xidx[x][1] for x in joins], np.int64)
        found, cost, kind, ea, t0, steps = route_nb(
            nid.setdefault(net, len(nid)), float(cap), int(sv), self.contact.get(spad, 0), src_ok, tgt_site, tgt_ok,
            join_e, join_i, st['tri_v'], st['tri_raw'], st['tri_e_raw'], self.voff,
            st['side_rev'], st['side_e'], st['etri'], st['edges'], st['blocked'],
            self.pad_dist(spad), tgt_row, tgt_c, tgt_d, st['emid'], n_order, base, ptr, ch_end, ch_net, capvals, cnt,
            av, st['fits_w'], st['fits_k'], RULES.clearance, NECK, self.hist,
            self.soft is not None, float(self.pres), self.thist,
            beside, float(self.favour), extra_slot, extra_now)
        res = None
        if found:
            end = self.end_at(targets[int(ea)]) if kind == 0 else ('x', joins[ea])
            res = {'cost': float(cost), 'steps': [tuple(int(v) for v in r) for r in steps],
                   't0': int(t0), 'end': end}
        return res

    def slipped(self, net, x_new, x_end):
        """Other nets' crossings between two crossings of one edge that a
        route joins without a chord: the join slides past them."""
        k = self.xs[x_new][0]
        o = self.order[k]
        i, j = sorted((o.index(x_new), o.index(x_end)))
        return {self.xs[x][1] for x in o[i + 1:j]} - {net}

    def chords_cross(self, t, a, b):
        p1, p2 = sorted((self.perim(t, a[0]), self.perim(t, a[1])))
        q1, q2 = self.perim(t, b[0]), self.perim(t, b[1])
        if min(abs(q - p) for q in (q1, q2) for p in (p1, p2)) < 1e-9:
            return False
        return (p1 < q1 < p2) != (p1 < q2 < p2)

    def planar_after(self, net, cap, src, res):
        """Commit res, and undo it if any of its chords crosses another."""
        n0 = self.nx
        touched = [res['t0']] + [t for _, _, t in res['steps']]
        saved = {t: list(self.chords[t]) for t in touched}
        nodes = self.commit(net, cap, src, res)
        if len(nodes) >= 2 and nodes[-1][0] == 'x' and nodes[-2][0] == 'x' and \
                self.xs[nodes[-1][1]][0] == self.xs[nodes[-2][1]][0] and \
                self.slipped(net, nodes[-2][1], nodes[-1][1]):
            self.undo(saved, n0)
            return None
        for t in set(touched):
            ch = self.chords[t]
            for a_ in range(len(ch)):
                for b_ in range(a_ + 1, len(ch)):
                    if not any(e[0] == 'x' and e[1] >= n0 for e in ch[a_][:2] + ch[b_][:2]):
                        continue
                    if self.chords_cross(t, ch[a_], ch[b_]):
                        self.undo(saved, n0)
                        return None
        return nodes

    def undo(self, saved, n0):
        for t2, c in saved.items():
            self.chords[t2] = c
        for x in range(n0, self.nx):
            k = self.xs[x][0]
            self.order[k].remove(x)
            del self.xs[x]
        self.nx = n0

    def route_commit(self, net, cap, src, targets, joins):
        """Route and commit; (None, None) if there is no route or it crosses itself."""
        res = self.route(net, cap, src, targets, joins)
        nodes = self.planar_after(net, cap, src, res) if res is not None else None
        return (res, nodes) if nodes is not None else (None, None)

    def tri_edges(self, t):
        a, b, c = self.tris[t]
        return [self.eid[(min(i, j), max(i, j))] for i, j in ((a, b), (b, c), (a, c))]

    def commit(self, net, cap, src, res):
        """Insert the route's crossings and chords; return its node list."""
        prev_end, t = self.end_at(src[1]), res['t0']
        nodes = [prev_end]
        placed = defaultdict(list)       # slots are counted among the edge's tracks before this route
        for k, s, nt in res['steps']:
            x = self.nx
            self.nx += 1
            self.xs[x] = (k, net, cap)
            self.order[k].insert(s + sum(1 for s0 in placed[k] if s0 <= s), x)
            placed[k].append(s)
            self.chords[t].append((prev_end, ('x', x), net))
            nodes.append(('x', x))
            prev_end, t = ('x', x), nt
        end = res['end']
        # a join along the edge just crossed is a chord too, so no later track
        # can cross that edge between its two ends
        self.chords[t].append((prev_end, end, net))
        nodes.append(end)
        return nodes


class Negotiation:
    """Negotiated congestion over a sketch: every net is routed as if it may
    cross others at a price, and contested places get dearer each round until
    no net crosses another. The result is then shortened."""

    def __init__(self, B, seed=0, verbose=False):
        self.sk = Sketch(B)
        self.seed = seed
        self.say = (lambda *a: print(*a, flush=True)) if verbose else (lambda *a: None)
        self.nets = self._terminals(B)
        self.order = sorted((n for n in sorted(self.nets) if len(self.nets[n]) > 1), key=self._span)
        self.routed, self.fails, self._copper = {}, {}, {}

    def _terminals(self, B):
        nets = defaultdict(list)
        for p in B['pads']:
            if not p['npth'] and p['net'] and (p['ref'], p['num']) in self.sk.by_pad:
                nets[p['net']].append((p['ref'], p['num']))
        for n in nets:            # one pad per site, or per contact of a cutout
            seen, keep = set(), []
            for key in nets[n]:
                s = self.sk.by_pad[key]
                k = (s.id, key[1] if s.kind == 'cutout' else None)
                if k not in seen:
                    seen.add(k)
                    keep.append(key)
            nets[n] = keep
        return nets

    def _span(self, net):
        P = np.array([self.sk.pads[k]['pos'] for k in self.nets[net]])
        return float(np.ptp(P[:, 0]) + np.ptp(P[:, 1]))

    def _start(self, net):
        keys = self.nets[net]
        return next((k for k in keys if self.sk.pads[k]['role'] == 'edge_connector'), keys[0])

    def _site(self, key):
        return self.sk.by_pad[key].id

    def _reached(self, key, tree):
        sv = self._site(key)
        return sv in tree and self.sk.sites[sv].kind != 'cutout'

    def _record(self, nodes, key, tree, joins):
        """Commit's nodes with pads named; adds the new copper to tree and joins."""
        sv, out = self._site(key), []
        for nd in nodes:
            if nd[0] == 'v':
                nd = ('p', key if nd[1] == sv else tree[nd[1]])
            else:
                joins.append(nd[1])
            out.append(nd)
        tree[sv] = key
        return out

    def _soft(self, net, key, tree, joins):
        self.sk.soft = net
        res = self.sk.route(net, RULES.width, (self._site(key), key), dict(tree), joins)
        self.sk.soft = None
        return res

    def route_nearest(self, net):
        """Join the pad nearest to the net's tree each time, crossing others at a price."""
        first = self._start(net)
        tree, joins, conns, fails = {self._site(first): first}, [], [], []
        rest = [k for k in self.nets[net] if k != first]
        while rest:
            P = np.array([self.sk.pads[k]['pos'] for k in rest])
            T = np.array([self.sk.sites[v].c for v in tree])
            key = rest.pop(int(np.argmin(np.min(np.linalg.norm(P[:, None] - T[None], axis=2), axis=1))))
            if self._reached(key, tree):
                continue
            res = self._soft(net, key, tree, joins)
            if res is None:
                fails.append(key)
                continue
            nodes = self.sk.commit(net, RULES.width, (self._site(key), key), res)
            conns.append((self._record(nodes, key, tree, joins), res['cost']))
        return conns, fails

    def route_cheapest(self, net, soft=False, first=None):
        """Join the pad with the cheapest route each time, with every other net
        fixed (soft: crossing them at a price), growing from pad first."""
        first = first or self._start(net)
        tree, joins, conns, fails = {self._site(first): first}, [], [], []
        rest = [k for k in self.nets[net] if k != first]
        while rest:
            best = None
            for key in list(rest):
                if self._reached(key, tree):
                    rest.remove(key)
                    continue
                res = self._soft(net, key, tree, joins) if soft else \
                    self.sk.route(net, RULES.width, (self._site(key), key), dict(tree), joins)
                if res is not None and (best is None or res['cost'] < best[0]):
                    best = (res['cost'], key, res)
            if best is None:
                fails += rest
                break
            key = best[1]
            rest.remove(key)
            src = (self._site(key), key)
            if soft:
                res, nodes = best[2], self.sk.commit(net, RULES.width, src, best[2])
            else:
                res, nodes = self.sk.route_commit(net, RULES.width, src, dict(tree), joins)
            if res is None:
                fails.append(key)
                continue
            conns.append((self._record(nodes, key, tree, joins), res['cost']))
        return conns, fails

    def copper(self, pad):
        if pad not in self._copper:
            self._copper[pad] = pad_copper(self.sk.B, pad)
        return self._copper[pad]

    def length(self, conns):
        sk, tot = self.sk, 0.0
        for out, _ in conns:
            P = [sk.mid(sk.xs[nd[1]][0]) for nd in out if nd[0] == 'x']
            tot += float(np.sum(np.linalg.norm(np.diff(P, axis=0), axis=1))) if len(P) > 1 else 0.0
            for nd, nb in ((out[0], out[1]), (out[-1], out[-2])):
                if nd[0] == 'p' and nb[0] == 'x':
                    tot += float(sk.pad_dist(nd[1])[sk.xs[nb[1]][0]])
        return tot

    def conflicts(self):
        """{(triangle, net, net)} where two nets cross, in a fixed order, and
        the count per triangle."""
        sk, pairs, bad = self.sk, {}, defaultdict(int)
        for net, conns in self.routed.items():
            for out, _ in conns:
                for u, v in zip(out, out[1:]):
                    if u[0] == v[0] == 'x' and sk.xs[u[1]][0] == sk.xs[v[1]][0]:
                        for other in sorted(sk.slipped(net, u[1], v[1])):
                            t = sk.etri[sk.xs[u[1]][0]][0]
                            bad[t] += 1
                            pairs[(t, *sorted((net, other)))] = 1
        for t, ch in sk.chords.items():
            for i, a in enumerate(ch):
                for b in ch[i + 1:]:
                    if a[2] != b[2] and sk.chords_cross(t, a, b):
                        bad[t] += 1
                        pairs[(t, *sorted((a[2], b[2])))] = 1
        return pairs, bad

    def negotiate(self, rounds):
        """Route until nothing crosses; True on success."""
        sk = self.sk
        sk.pres, order = PRES0, list(self.order)
        if self.seed:
            random.Random(self.seed).shuffle(order)
        for rnd in range(rounds):
            for net in order:
                sk.remove_net(net)
                self.routed.pop(net, None)
                self.routed[net], self.fails[net] = self.route_nearest(net)
            pairs, bad = self.conflicts()
            self.say(f'round {rnd}: {sum(bad.values())} crossings, price {sk.pres:.0f}')
            if not pairs:
                return not any(self.fails.values())
            hot = list(dict.fromkeys(n for p in pairs for n in p[1:]))
            order = hot + [n for n in order if n not in hot]
            for t in bad:
                sk.thist[t] += 1.0
                for m in sk.tri_edges(t):
                    sk.hist[m] += HIST
            sk.pres *= PRES_MULT
        return False

    def _state(self):
        return self.sk.order, self.sk.xs, self.sk.chords, self.sk.nx

    def _restore(self, state):
        self.sk.order, self.sk.xs, self.sk.chords, self.sk.nx = state

    def try_flip(self, net, keep=True):
        """Route net as if the nets it would cross were absent, then re-route
        those after it. Returns the length saved; the state changes only if
        that is positive and keep is set."""
        snap = copy.deepcopy(self._state())
        old = self.length(self.routed[net])
        self.sk.remove_net(net)
        self.sk.pres = FLIP_PRES
        free, _ = self.route_cheapest(net, soft=True)
        block = {n for t, ch in self.sk.chords.items() for a in ch if a[2] == net
                 for b in ch if b[2] != net and self.sk.chords_cross(t, a, b) for n in (b[2],)}
        alone = self.length(free)
        self.sk.remove_net(net)
        if not block or alone > old / FLIP_RATIO:
            self._restore(snap)
            return 0.0
        group = [net] + [n for n in self.order if n in block]
        before = old + sum(self.length(self.routed[n]) for n in group[1:])
        for n in group[1:]:
            self.sk.remove_net(n)
        cleared, seq = copy.deepcopy(self._state()), list(group)
        for _ in range(8):
            self._restore(copy.deepcopy(cleared))
            new = {n: self.route_cheapest(n) for n in seq}
            bad = [n for n in seq if new[n][1]]
            if not bad:
                break
            seq = bad + [n for n in seq if n not in bad]
        after = sum(self.length(c) for c, _ in new.values())
        if bad or after >= before - 1.0:
            self._restore(snap)
            return 0.0
        if keep:
            self.routed.update({n: c for n, (c, _) in new.items()})
        else:
            self._restore(snap)
        return before - after

    def shorten(self, flips, polishes):
        for _ in range(flips):
            gain, net = max((self.try_flip(n, keep=False), n) for n in self.order)
            if gain < 1.0:
                break
            self.try_flip(net)
            self.say(f'{net} re-routed first: {gain:.0f} shorter')
        for _ in range(polishes):
            gain = 0.0
            for net in self.order:
                snap, old = copy.deepcopy(self._state()), self.length(self.routed[net])
                self.sk.remove_net(net)
                conns, fails = self.route_cheapest(net)
                new = self.length(conns)
                if fails or new >= old - 1e-6:
                    self._restore(snap)
                    continue
                self.routed[net], gain = conns, gain + old - new
            if gain < 1.0:
                break

    def topology(self):
        """The routes as a graph; crossings are spread evenly over their edge's free part."""
        sk, ids, edges = self.sk, {}, []
        for net, conns in self.routed.items():
            for out, _ in conns:
                path = [ids.setdefault((net, nd), len(ids)) for nd in out]
                edges += zip(path, path[1:])
        nets = sorted(self.nets)
        T = {'nets': nets, 'xy': [], 'net': [], 'term': [], 'edges': edges, 'edge': []}
        for net, nd in ids:
            T['net'].append(nets.index(net))
            if nd[0] == 'p':
                T['xy'].append(sk.by_pad[nd[1]].c.tolist())
                T['term'].append(f'{nd[1][0]}.{nd[1][1]}')
                T['edge'].append(-1)
                continue
            k = sk.xs[nd[1]][0]
            A, B = (sk.sites[v] for v in sk.mesh.edges[k])
            u = (B.c - A.c) / float(np.linalg.norm(B.c - A.c))
            p, q = A.c + (A.rho + RULES.clearance) * u, B.c - (B.rho + RULES.clearance) * u
            if (q - p) @ u <= 0:
                p, q = A.c + 0.45 * (B.c - A.c), A.c + 0.55 * (B.c - A.c)
            T['xy'].append((p + (q - p) * (sk.order[k].index(nd[1]) + 1) / (len(sk.order[k]) + 1)).tolist())
            T['term'].append(None)
            T['edge'].append(int(k))
        return T


def search(B, seed=0, rounds=40, flips=12, polishes=3, verbose=False):
    """A crossing-free topology of board B and its cost, or None. The result
    depends only on the arguments."""
    n = Negotiation(B, seed, verbose)
    if not n.negotiate(rounds):
        return None
    n.shorten(flips, polishes)
    if n.conflicts()[0]:
        return None
    cost = refine(n)
    return n.topology(), cost


def _job(args):
    B, rules, nets, seed, rounds = args
    RULES.use(rules, nets)
    return search(B, seed, rounds)


def ranked(B, rules, seeds, rounds, jobs=None, say=print, nets=None):
    """[(cost, topology)] of the different topologies over a number of seeds, cheapest first."""
    found, seen = [], set()
    with ProcessPoolExecutor(jobs or max(1, (os.cpu_count() or 2) - 1)) as pool:
        for seed, r in enumerate(pool.map(_job, [(B, rules, nets, s, rounds) for s in range(seeds)])):
            say(f'seed {seed}: ' + (f'cost {r[1] / rules.scale:.1f}' if r else 'no crossing-free topology'))
            if r:
                found.append((r[1], seed, r[0]))
    if not found:
        raise SearchError(f'no crossing-free topology in {seeds} seeds of {rounds} rounds; '
                          'try more seeds or narrower tracks, and check that the nets can be '
                          'joined on one layer without crossing')
    out = []
    for cost, _, topo in sorted(found, key=lambda f: f[:2]):
        key = repr(sorted(topo.items()))
        if key not in seen:
            seen.add(key)
            out.append((cost, topo))
    return out
