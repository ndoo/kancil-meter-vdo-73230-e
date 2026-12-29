"""Joint placement: every crossing of a topology placed at once.

One linear program per round, with clearance between segments that share no
portal added as linearised cuts. Slack left on a pitch or a cut measures a
capacity shortfall where it occurs.
"""
import json
import math
import time
from collections import Counter, defaultdict

import numpy as np
import shapely
from scipy.optimize import linprog
from scipy.sparse import coo_matrix
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

from .config import RULES
from .portals import CHORD, Portal, Portals
from .sleeves import cross

NDIR = 16
METHOD = 'highs-ds'
DIRS = np.array([[math.cos(2 * math.pi * j / NDIR), math.sin(2 * math.pi * j / NDIR)]
                 for j in range(NDIR)])
SLACK_COST = 1e3      # per unit of missing room, against 1 per unit of length
MARGIN = 1.0          # pairs closer than clearance + MARGIN get a cut
TRUST = 1.0           # most a crossing moves in one round
LEAD_MAX = 5.0        # finger lead may run this much past exit_lead
TRUST_MIN = 0.05
KRED_COST = 100.0     # per unit of clearance taken off per unit of track
TEE_REACH = 4.0       # units either side of a junction held straight
TEE_COST = 20.0       # per unit a fork junction sits off its through-track's line
NECK_COST = 10.0      # per unit of width taken off per unit of track, against 1 per unit of length
TOL = 1e-3
FAN = np.radians(np.arange(-15.0, 15.1, 3.0))   # length rows about each segment's heading
BUNDLE_COST = 0.05    # per unit of gap above pitch per unit of run, against 1 per unit of length
RESTORE_MIN = 1.0     # shortest stretch the restore pass widens on its own
BEND_ROUNDS = (3, 6)  # rounds after which segments still through an obstacle get bend points


def tangent_from(a, b, ring, q):
    """Supporting line through a of the obstacle bounded by ring, on the side
    of segment a-b where its nearest point q lies, as (normal away from the
    obstacle, point on the line). A cut on this line holds a fixed end and
    leaves the other end free to wrap the obstacle."""
    d = b - a
    L = np.linalg.norm(d)
    if L < 1e-6:
        return None
    u = d / L
    sg = 1.0 if cross(u, q - a) > 0 else -1.0
    V = np.asarray(ring.coords)
    V = V[np.linalg.norm(V - a, axis=1) < L + 2.0]
    rel = V - a
    ahead = rel @ u > 0
    if not ahead.any():
        return None
    rel = rel[ahead]
    th = sg * np.arctan2(rel[:, 0] * u[1] * -1 + rel[:, 1] * u[0], rel @ u)
    k = int(np.argmin(th))
    if th[k] <= 1e-6:
        return None
    ang = sg * th[k]
    c, s_ = math.cos(ang), math.sin(ang)
    u2 = np.array([c * u[0] - s_ * u[1], s_ * u[0] + c * u[1]])
    n = -sg * np.array([-u2[1], u2[0]])
    return n, a + rel[k] @ u2 * u2


def seg_closest(p1, p2, q1, q2):
    """Closest points of two segments: (alpha, beta, pa, pb)."""
    best = None
    for a, b in ((0.0, None), (1.0, None), (None, 0.0), (None, 1.0)):
        if a is not None:
            pa = p1 + a * (p2 - p1)
            d = q2 - q1
            L2 = d @ d
            b = 0.0 if L2 < 1e-18 else min(max((pa - q1) @ d / L2, 0.0), 1.0)
        else:
            pb = q1 + b * (q2 - q1)
            d = p2 - p1
            L2 = d @ d
            a = 0.0 if L2 < 1e-18 else min(max((pb - p1) @ d / L2, 0.0), 1.0)
        pa, pb = p1 + a * (p2 - p1), q1 + b * (q2 - q1)
        dd = np.linalg.norm(pa - pb)
        if best is None or dd < best[0]:
            best = (dd, a, b, pa, pb)
    # proper crossing
    r, s = p2 - p1, q2 - q1
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) > 1e-12:
        w = q1 - p1
        a = (w[0] * s[1] - w[1] * s[0]) / den
        b = (w[0] * r[1] - w[1] * r[0]) / den
        if 0 <= a <= 1 and 0 <= b <= 1:
            x = p1 + a * r
            return 0.0, a, b, x, x
    return best


class Joint:
    """Variables: crossing position t on every portal, then per segment its
    length bound L and its width w, then one slack per constraint group."""

    def __init__(self, po):
        self.po = po
        self.var = {}
        for bi, seq in enumerate(po.seq):
            for P in seq:
                self.var[(P.key, bi)] = len(self.var)
        self.nprev = {}
        self.ldirs = {}
        self.forks = {}
        self._rings = {}
        self.junc = defaultdict(list)       # parent -> [(insert before seq index, var, Portal)]
        self.add_junctions()
        self.leads = {}
        for bi, b in enumerate(po.bands):
            for e in (0, 1):
                st = b['ends'][e]
                if st[0] == 'pad' and st[1].kind == 'finger':
                    key = ('lead', bi, e)
                    self.var[(key, bi)] = v = len(self.var)
                    po.pos[(key, bi)] = 0.0
                    self.leads[(bi, e)] = (v, st[1].root + RULES.exit_lead * st[1].axis, st[1].axis)
        self.lead_vars = {v for v, _, _ in self.leads.values()}
        # a cutout or ring end slides along its contact, so the exit angle is placed with the rest
        self.ends = {}
        for bi, b in enumerate(po.bands):
            for e in (0, 1):
                st = b['ends'][e]
                if st[0] == 'pad' and slides(po, st):
                    key = ('end', bi, e)
                    self.var[(key, bi)] = v = len(self.var)
                    po.pos[(key, bi)] = 0.0
                    self.ends[(bi, e)] = (v, None, np.zeros(2))
        self.end_vars = {v for v, _, _ in self.ends.values()}
        self.aux = self.lead_vars | self.end_vars
        self.nx = len(self.var)

    def add_junctions(self):
        """A fork junction where the parent only touches the junction's mesh
        edge and turns back has no crossing of its own: it gets a variable on
        that edge, inserted into the parent's path where it adds least length."""
        po = self.po
        for bi, b in enumerate(po.bands):
            for e in (0, 1):
                if b['ends'][e][0] != 'fork':
                    continue
                par = next(i for i, bb in enumerate(po.bands) if bb is b['ends'][e][1])
                j = np.asarray(b['pts'][-1 if e else 0], float)
                near = [P for P in po.seq[par]
                        if np.linalg.norm(P.A + po.pos[(P.key, par)] * P.u - j) < 0.5]
                if near:
                    self.forks[(bi, e)] = (self.var[(near[0].key, par)], near[0].A, near[0].u)
                    continue
                ek = po.sleeves.node_edge[b['nodes'][-1 if e else 0]]
                i0, i1 = po.E[ek]
                P = Portal(('j', int(ek), par, bi), po.S[i0].c, po.S[i1].c)
                P.tracks = [par]
                v = len(self.var)
                self.var[(P.key, par)] = v
                po.pos[(P.key, par)] = float((j - P.A) @ P.u)
                pp = po.bands[par]
                path = [np.asarray(pp['p0'], float)] + \
                       [P_.A + po.pos[(P_.key, par)] * P_.u for P_ in po.seq[par]] + \
                       [np.asarray(pp['p1'], float)]
                cost = [np.linalg.norm(path[k] - j) + np.linalg.norm(path[k + 1] - j) -
                        np.linalg.norm(path[k + 1] - path[k]) for k in range(len(path) - 1)]
                self.junc[par].append((int(np.argmin(cost)), v, P))
                self.forks[(bi, e)] = (v, P.A, P.u)
        # a pad end approached through a touch of a mesh edge: the touch picks
        # the side of the pad's own opening the track comes in by
        for bi, b in enumerate(po.bands):
            nodes = b.get('nodes')
            if not nodes or len(nodes) < 3:
                continue
            for e in (0, 1):
                kind = b['ends'][e]
                if kind[0] != 'pad' or kind[1].kind == 'finger':
                    continue
                seq = po.seq[bi]
                if seq and seq[-1 if e else 0].key[0] == 'r':
                    continue        # end rays already bend this end
                q = len(nodes) - 2 if e else 1
                ek = po.sleeves.node_edge[nodes[q]]
                if ek < 0:
                    continue
                j = np.asarray(b['pts'][q], float)
                if any(np.linalg.norm(P.A + po.pos[(P.key, bi)] * P.u - j) < 0.5 for P in po.seq[bi]):
                    continue
                key = ('a', int(ek), bi, q)
                if (key, bi) in self.var:
                    continue
                i0, i1 = po.E[ek]
                P = Portal(key, po.S[i0].c, po.S[i1].c)
                P.tracks = [bi]
                self.var[(key, bi)] = v = len(self.var)
                po.pos[(key, bi)] = float((j - P.A) @ P.u)
                self.junc[bi].append((len(po.seq[bi]) if e else 0, v, P))

    def fork_pt(self, bi, e):
        """A fork joins its parent at the parent's crossing of the mesh edge
        the topology put the junction on, so the order there is kept."""
        po = self.po
        key = (bi, e)
        if key not in self.forks:
            b = po.bands[bi]
            par = next(i for i, bb in enumerate(po.bands) if bb is b['ends'][e][1])
            j = np.asarray(b['pts'][-1 if e else 0], float)
            # the parent's crossing nearest the junction node: a touch of the
            # junction's edge that turns back is not recorded as a crossing
            P = min(po.seq[par], key=lambda P: np.linalg.norm(P.A + po.pos[(P.key, par)] * P.u - j))
            self.forks[key] = (self.var[(P.key, par)], P.A, P.u)
        return self.forks[key]

    def points(self, bi):
        po = self.po
        ends = []
        for e, p in ((0, po.bands[bi]['p0']), (1, po.bands[bi]['p1'])):
            if po.bands[bi]['ends'][e][0] == 'fork':
                ends.append(self.fork_pt(bi, e))
            elif (bi, e) in self.ends and self.ends[(bi, e)][1] is not None:
                ends.append(self.ends[(bi, e)])
            else:
                ends.append((-1, np.asarray(p, float), np.zeros(2)))
        pts = [ends[0]]
        if (bi, 0) in self.leads:
            pts.append(self.leads[(bi, 0)])
        jn = sorted(self.junc.get(bi, []), key=lambda x: x[0])
        for k, P in enumerate(po.seq[bi]):
            for kk, v, Q in jn:
                if kk == k:
                    pts.append((v, Q.A, Q.u))
            pts.append((self.var[(P.key, bi)], P.A, P.u))
        for kk, v, Q in jn:
            if kk >= len(po.seq[bi]):
                pts.append((v, Q.A, Q.u))
        if (bi, 1) in self.leads:
            pts.append(self.leads[(bi, 1)])
        pts.append(ends[1])
        return pts

    def build(self):
        po = self.po
        self.P = {bi: self.points(bi) for bi in range(len(po.bands))}
        self.segs, self.sid, self.adj = [], {}, {}
        # widths are placed here; the topology's channel widths only chose the topology
        for bi, pts in self.P.items():
            for i in range(len(pts) - 1):
                free = any(pts[j][0] >= 0 and pts[j][0] not in self.aux for j in (i, i + 1))
                cap, k = po.bands[bi]['cap'], RULES.clearance
                lo = min(RULES.neck_floor, cap) if free else cap
                self.sid[(bi, i)] = len(self.segs)
                self.segs.append([bi, i, cap, lo, k])
            own = {self.var[(P.key, bi)] for P in po.seq[bi]} | {v for _, v, _ in self.junc.get(bi, [])}
            for i, (v, _, _) in enumerate(pts):
                if v in own:
                    self.adj[v] = [self.sid[(bi, j)] for j in (i - 1, i) if (bi, j) in self.sid]
        self.ns = len(self.segs)
        self.bounds, self.wbound = [None] * self.nx, {}
        for v in self.lead_vars:
            self.bounds[v] = (0.0, LEAD_MAX)
        for v in self.end_vars:
            self.bounds[v] = (0.0, 0.0)
        self.bad_bounds = []
        for bi, seq in enumerate(po.seq):
            for P in list(seq) + [Q for _, _, Q in self.junc.get(bi, [])]:
                v = self.var[(P.key, bi)]
                caps = [self.segs[s][2] for s in self.adj[v]]
                floors = [self.segs[s][3] for s in self.adj[v]]
                ivc = po.free_at(P, bi, max(caps), RULES.clearance)
                ivm = po.free_at(P, bi, min(floors), RULES.clearance)
                if ivm is None:
                    t = po.pos[(P.key, bi)]
                    self.bounds[v] = (t, t)
                    self.bad_bounds.append((po.bands[bi]['net'], P.key))
                    continue
                self.bounds[v] = ivm
                if ivc is None:
                    # closed at the cap: the widest class that has room caps the
                    # segments either side of this crossing
                    fit_w = next((c for c in RULES.widths if c <= max(caps) + 1e-9 and
                                  po.free_at(P, bi, c, RULES.clearance) is not None), min(floors))
                    for sg in self.adj[v]:
                        self.segs[sg][2] = min(self.segs[sg][2], max(fit_w, self.segs[sg][3]))
                    caps = [self.segs[sg][2] for sg in self.adj[v]]
                    ivc = po.free_at(P, bi, max(caps), RULES.clearance)
                if ivc is not None and max(caps) > min(floors) + 1e-9:
                    dw = max(caps) - min(floors)
                    self.wbound[v] = (ivc, ivm, max(caps), dw)

    def extra(self, a, b):
        """RULES.extra between the nets of two bands."""
        return RULES.extra(self.po.bands[a]['net'], self.po.bands[b]['net'])

    def key_of(self, v):
        if not hasattr(self, '_keyof'):
            self._keyof = {}
            for bi, seq in enumerate(self.po.seq):
                for P in list(seq) + [Q for _, _, Q in self.junc.get(bi, [])]:
                    self._keyof[self.var[(P.key, bi)]] = P
        return self._keyof[v]

    def xy(self, pt, t):
        v, A, u = pt
        return A + (t[v] if v >= 0 else 0.0) * u

    def coords(self, t):
        return {bi: np.array([self.xy(p, t) for p in pts]) for bi, pts in self.P.items()}

    def W(self, s):
        return self.nx + self.ns + s

    def Kv(self, s):
        return self.nx + 2 * self.ns + s

    def proj(self, pt, n, sg=1.0):
        """sg * n.x of a point: (terms, const)."""
        v, A, u = pt
        terms = [(sg * float(n @ u), v)] if v >= 0 else []
        return terms, sg * float(n @ A)

    def solve(self, t0, w0, k0, trust, fixed_w, seglen):
        po = self.po
        rows, cols, vals, rhs = [], [], [], []
        nvar = self.nx + 3 * self.ns
        slack = []
        nrow = [0]

        def le(terms, b):
            for c, j in terms:
                if c != 0.0:
                    rows.append(nrow[0]); cols.append(j); vals.append(c)
            rhs.append(b)
            nrow[0] += 1

        def ge(terms, b, sv=None):
            t_ = [(-c, j) for c, j in terms]
            if sv is not None:
                t_.append((-1.0, sv))
            le(t_, -b)

        # length: d.(x2 - x1) <= L
        for si, (bi, i, cap, lo, k) in enumerate(self.segs):
            p1, p2 = self.P[bi][i], self.P[bi][i + 1]
            for d in list(DIRS) + self.ldirs.get(si, []):
                a1, c1 = self.proj(p1, d, -1.0)
                a2, c2 = self.proj(p2, d)
                le(a1 + a2 + [(-1.0, self.nx + si)], -(c1 + c2))
        # portal bounds as a function of the widths of the adjacent segments
        for v, (ivc, ivm, cap, dw) in self.wbound.items():
            for s in self.adj[v]:
                g_lo = (ivc[0] - ivm[0]) / dw
                g_hi = (ivm[1] - ivc[1]) / dw
                # t >= ivc0 + g_lo (w - cap);  t <= ivc1 - g_hi (w - cap)
                ge([(1.0, v), (-g_lo, self.W(s))], ivc[0] - g_lo * cap)
                le([(1.0, v), (g_hi, self.W(s))], ivc[1] + g_hi * cap)
        # order and pitch along each portal
        seen = set()
        for bi, seq in enumerate(po.seq):
            for P in seq:
                if P.key in seen:
                    continue
                seen.add(P.key)
                for r in range(len(P.tracks) - 1):
                    a, b = P.tracks[r], P.tracks[r + 1]
                    va, vb = self.var[(P.key, a)], self.var[(P.key, b)]
                    if po.bands[a]['net'] == po.bands[b]['net']:
                        ge([(1.0, vb), (-1.0, va)], 0.0)
                        continue
                    sv = nvar + len(slack)
                    slack.append(('pitch', po.bands[a]['net'], po.bands[b]['net'],
                                  tuple(np.round(P.A + t0[va] * P.u, 1))))
                    for sa in self.adj[va]:
                        for sb in self.adj[vb]:
                            ge([(1.0, vb), (-1.0, va), (-0.5, self.W(sa)), (-0.5, self.W(sb)),
                                (-0.5, self.Kv(sa)), (-0.5, self.Kv(sb))],
                               self.extra(a, b), sv)
        # clearance cuts
        for kind, data, tag in self.cut_list:
            sv = nvar + len(slack)
            slack.append(tag)
            if kind == 'pair':
                sa, sb, n, k = data
                ba, ia = self.segs[sa][:2]
                bb, ib = self.segs[sb][:2]
                for pa in (self.P[ba][ia], self.P[ba][ia + 1]):
                    for pb in (self.P[bb][ib], self.P[bb][ib + 1]):
                        ta, ca = self.proj(pa, n)
                        tb, cb = self.proj(pb, n, -1.0)
                        ge(ta + tb + [(-0.5, self.W(sa)), (-0.5, self.W(sb)),
                                      (-0.5, self.Kv(sa)), (-0.5, self.Kv(sb))],
                           0.005 + self.extra(ba, bb) - ca - cb, sv)
            else:
                s, n, q, wcur = data
                bi, i = self.segs[s][:2]
                for p in (self.P[bi][i], self.P[bi][i + 1]):
                    tp, cp = self.proj(p, n)
                    ge(tp + [(-0.5, self.W(s))], float(n @ q) - 0.5 * wcur
                       + (0.0 if any(p_[0] in self.end_vars for p_ in (self.P[bi][i], self.P[bi][i + 1]))
                          else 0.005) - cp, sv)
        # the through-track runs straight across a fork junction
        tee = []
        for (bi, e), (v, A_, u_) in self.forks.items():
            par = next(i for i, bb in enumerate(po.bands) if bb is po.bands[bi]['ends'][e][1])
            pts = self.P[par]
            i = next((q for q, p in enumerate(pts) if p[0] == v), None)
            if i is None or i == 0 or i == len(pts) - 1:
                continue
            X = np.array([self.xy(p, t0) for p in pts])
            ia, ib = i - 1, i + 1
            while ia > 0 and np.linalg.norm(X[ia] - X[i]) < TEE_REACH:
                ia -= 1
            while ib < len(pts) - 1 and np.linalg.norm(X[ib] - X[i]) < TEE_REACH:
                ib += 1
            pa, pj, pb = pts[ia], pts[i], pts[ib]
            d = self.xy(pb, t0) - self.xy(pa, t0)
            if np.linalg.norm(d) < 1e-6:
                continue
            n = np.array([-d[1], d[0]]) / np.linalg.norm(d)
            sv = nvar + len(slack)
            tee.append(len(slack))
            slack.append(('tee', po.bands[par]['net'], tuple(np.round(self.xy(pj, t0), 1))))
            tj, cj = self.proj(pj, n)
            for q in (pa, pb):
                tq, cq = self.proj(q, n, -1.0)
                le(tj + tq + [(-1.0, sv)], -(cj + cq))
                tq, cq = self.proj(q, n)
                tj2, cj2 = self.proj(pj, n, -1.0)
                le(tj2 + tq + [(-1.0, sv)], -(cj2 + cq))
        # neighbours on a portal that run together far enough are pulled one clearance apart
        pull = []
        for sa, sb, n, span, tag in self.bundle_terms(t0):
            sv = nvar + len(slack)
            pull.append((len(slack), span))
            slack.append(tag)
            terms, const = [], 0.0
            for (si, sg) in ((sa, 1.0), (sb, -1.0)):
                bi, i = self.segs[si][:2]
                for p in (self.P[bi][i], self.P[bi][i + 1]):
                    tp, cp = self.proj(p, n, 0.5 * sg)
                    terms += tp
                    const += cp
            le(terms + [(-0.5, self.W(sa)), (-0.5, self.W(sb)),
                        (-0.5, self.Kv(sa)), (-0.5, self.Kv(sb)), (-1.0, sv)],
               self.extra(self.segs[sa][0], self.segs[sb][0]) - const)
        nall = nvar + len(slack)
        A = coo_matrix((vals, (rows, cols)), shape=(nrow[0], nall)).tocsr()
        c = np.zeros(nall)
        c[self.nx:self.nx + self.ns] = 1.0
        c[self.nx + self.ns:self.nx + 2 * self.ns] = -NECK_COST * np.maximum(seglen, 0.1)
        c[self.nx + 2 * self.ns:nvar] = -KRED_COST * np.maximum(seglen, 0.1)
        c[nvar:] = SLACK_COST
        c[[nvar + q for q in tee]] = TEE_COST
        for q, span in pull:
            c[nvar + q] = BUNDLE_COST * span
        bnds = []
        for v in range(self.nx):
            lo, hi = self.bounds[v]
            lo, hi = max(lo, t0[v] - trust[v]), min(hi, t0[v] + trust[v])
            if lo > hi:
                lo = hi = min(max(t0[v], self.bounds[v][0]), self.bounds[v][1])
            bnds.append((lo, hi))
        bnds += [(0, None)] * self.ns
        for si, seg in enumerate(self.segs):
            bnds.append((w0[si], w0[si]) if fixed_w else (seg[3], seg[2]))
        for si, seg in enumerate(self.segs):
            bnds.append((k0[si], k0[si]) if fixed_w else (min(RULES.clearance_reduced, seg[4]), seg[4]))
        bnds += [(0, None)] * len(slack)
        res = linprog(c, A_ub=A, b_ub=np.array(rhs), bounds=bnds, method=METHOD)
        if res.status != 0:
            raise RuntimeError(res.message)
        x = res.x
        sl = [(slack[i], x[nvar + i]) for i in range(len(slack))
              if x[nvar + i] > TOL and slack[i][0] != 'bundle']
        return (x[:self.nx], x[self.nx + self.ns:self.nx + 2 * self.ns], x[self.nx + 2 * self.ns:nvar],
                float(x[self.nx:self.nx + self.ns].sum()), sl)

    def bundle_terms(self, t0):
        """For each segment, the nearest segment of each other net within
        BUNDLE_REACH, heading within BUNDLE_ANGLE, with nothing between them;
        kept for track pairs that run so for BUNDLE_MIN in all.
        (seg a, seg b, normal from b to a, span, tag)."""
        po = self.po
        C = self.coords(t0)
        P1 = np.array([C[bi][i] for bi, i, *_ in self.segs])
        P2 = np.array([C[bi][i + 1] for bi, i, *_ in self.segs])
        L = np.linalg.norm(P2 - P1, axis=1)
        geo = shapely.linestrings(np.stack([P1, P2], axis=1))
        tree = STRtree(geo)
        free = po.sleeves.free
        shapely.prepare(free)
        band_of = np.array([sg[0] for sg in self.segs])
        names = {n: i for i, n in enumerate(sorted({b['net'] for b in po.bands}))}
        net_of = np.array([names[b['net']] for b in po.bands])[band_of]
        U = (P2 - P1) / np.maximum(L, 1e-9)[:, None]
        ia, ib = tree.query(geo, predicate='dwithin', distance=RULES.bundle_reach)
        ok = (band_of[ib] > band_of[ia]) & (net_of[ia] != net_of[ib]) & (L[ia] > 1e-6) & (L[ib] > 1e-6)
        ok &= np.abs((U[ia] * U[ib]).sum(axis=1)) >= math.cos(math.radians(RULES.bundle_angle))
        ia, ib = ia[ok], ib[ok]
        d = shapely.distance(geo[ia], geo[ib])
        o = np.lexsort((d, band_of[ib], ia))
        ia, ib, d = ia[o], ib[o], d[o]
        first = np.ones(len(ia), bool)
        first[1:] = (ia[1:] != ia[:-1]) | (band_of[ib[1:]] != band_of[ib[:-1]])
        first &= d > 1e-6
        ia, ib, d = ia[first], ib[first], d[first]
        gap = shapely.shortest_line(geo[ia], geo[ib])
        clear = shapely.contains(free, gap)
        g, o = tree.query(gap, predicate='intersects')
        clear[g[(net_of[o] != net_of[ia[g]]) & (net_of[o] != net_of[ib[g]])]] = False
        xy = shapely.get_coordinates(gap).reshape(-1, 2, 2)
        runs = defaultdict(list)
        for q in np.nonzero(clear)[0]:
            x, y = int(ia[q]), int(ib[q])
            runs[(band_of[x], band_of[y])].append((x, y, (xy[q, 0] - xy[q, 1]) / d[q], L[x]))
        out = []
        for (ba, bb), lst in runs.items():
            if sum(x[3] for x in lst) < RULES.bundle_min:
                continue
            for a, b, n, span in lst:
                out.append((a, b, n, span, ('bundle', po.bands[ba]['net'], po.bands[bb]['net'])))
        return out

    def add_bends(self, t):
        """A segment that still runs through an obstacle at the narrowest
        width has no vertex to bend at: it gets portals on rays about the
        nearest site's centre, every 10 degrees between its ends."""
        po = self.po
        C = self.coords(t)
        cen = np.array([s.c for s in po.S])
        n = 0
        for bi, i, *_ in list(self.segs):
            p, q = C[bi][i], C[bi][i + 1]
            net = po.bands[bi]['net']
            out = LineString([p, q]).difference(po.allowed(net, RULES.neck_floor, RULES.clearance, 0.0)[0])
            if out.length < 0.3:
                continue
            m = np.array(out.interpolate(0.5, normalized=True).coords[0]) if out.geom_type == 'LineString' \
                else np.array(max(out.geoms, key=lambda g: g.length).interpolate(0.5, normalized=True).coords[0])
            cutouts = [k for k, s in enumerate(po.S) if s.kind == 'cutout' and s.covers(m)]
            c = cen[cutouts[0]] if cutouts else cen[np.argmin(np.linalg.norm(cen - m, axis=1))]
            a0, a1 = (math.atan2(*(x - c)[::-1]) for x in (p, q))
            sw = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
            cnt = int(abs(sw) / math.radians(10))
            pts = self.P[bi][:i + 1]
            seqv = {self.var[(P.key, bi)] for P in po.seq[bi]}
            k = sum(x[0] in seqv for x in pts)
            lst = self.junc[bi]
            same = [x for x in lst if x[0] == k]
            at = sum(x[1] in {y[0] for y in pts} for x in same)
            new = []
            for j in range(1, cnt + 1):
                a = a0 + sw * j / (cnt + 1)
                d = np.array([math.cos(a), math.sin(a)])
                P = Portal(('b', bi, len(self.var), j), c, c + 20.0 * d)
                P.tracks = [bi]
                r = np.linalg.norm(p - c) + (np.linalg.norm(q - c) - np.linalg.norm(p - c)) * j / (cnt + 1)
                po.pos[(P.key, bi)] = r
                iv = po.free_at(P, bi, RULES.neck_floor, RULES.clearance)
                self.var[(P.key, bi)] = v = len(self.var)
                po.pos[(P.key, bi)] = r if iv is None else min(max(r, iv[0] + 0.02), iv[1])
                new.append((k, v, P))
            if new:
                self.junc[bi] = [x for x in lst if x[0] != k] + same[:at] + new + same[at:]
                n += 1
                print(f'  bend points: {len(new)} for {net} about {np.round(c, 1)}', flush=True)
        if n:
            self.nx = len(self.var)
            self.nprev, self.ldirs = {}, {}
            if hasattr(self, '_keyof'):
                del self._keyof
            self.build()
        return n

    def make_cuts(self, t, w, kk):
        po = self.po
        C = self.coords(t)
        geo = []
        for bi, i, cap, lo, k in self.segs:
            p, q = C[bi][i], C[bi][i + 1]
            geo.append(LineString([p, q]) if np.linalg.norm(q - p) > 1e-9 else Point(p))
        tree = STRtree(geo)
        cuts, nviol = [], 0
        for a, (bi, i, capa, loa, ka) in enumerate(self.segs):
            wa = w[a]
            pa1, pa2 = C[bi][i], C[bi][i + 1]
            for b in tree.query(geo[a].buffer(wa / 2 + RULES.clearance + RULES.extra_max + 1.0 + MARGIN)):
                if b <= a:
                    continue
                bj, j, capb, lob, kb = self.segs[b]
                if po.bands[bj]['net'] == po.bands[bi]['net']:
                    continue
                k = (kk[a] + kk[b]) / 2 + self.extra(bi, bj)
                r = wa / 2 + k + w[b] / 2
                pb1, pb2 = C[bj][j], C[bj][j + 1]
                d, al, be, xa, xb = seg_closest(pa1, pa2, pb1, pb2)
                if d > r + MARGIN:
                    continue
                if d < r - TOL:
                    nviol += 1
                if d > 1e-6:
                    n = (xa - xb) / d
                else:
                    n = self.nprev.get((a, b))
                    if n is None:
                        sv = pb2 - pb1
                        n = np.array([-sv[1], sv[0]]) / max(np.linalg.norm(sv), 1e-12)
                        if n @ ((pa1 + pa2) / 2 - (pb1 + pb2) / 2) < 0:
                            n = -n
                self.nprev[(a, b)] = n
                cuts.append(('pair', (a, b, n, k),
                             ('pair', po.bands[bi]['net'], po.bands[bj]['net'], tuple(np.round((xa + xb) / 2, 1)))))
            # a cutout end as wide as its contact sits exactly at the clearance
            at_end = any(p[0] in self.end_vars for p in (self.P[bi][i], self.P[bi][i + 1]))
            chord = 0.0 if at_end else CHORD
            reg, pr = po.allowed(po.bands[bi]['net'], wa, ka, chord)
            g = geo[a]
            near = g.buffer(MARGIN)
            if pr.contains(near):
                continue
            # tangent line at the nearest point of every obstacle within reach
            rings, rtree = self.rings(po.bands[bi]['net'], wa, ka, reg, chord)
            for ri in rtree.query(near):
                ring = rings[ri]
                if not ring.intersects(near):
                    continue
                if g.intersects(ring):
                    # through the obstacle: cut from the middle of each part
                    # outside, toward the nearest free boundary
                    out = g.difference(reg)
                    ms = [pc.interpolate(0.5, normalized=True) for pc in getattr(out, 'geoms', [out])
                          if not pc.is_empty and pc.length > 1e-6 and pc.distance(ring) < 1e-6]
                    for m in ms:
                        nviol += 1
                        q = nearest_points(ring, m)[0]
                        qv, mv = np.array(q.coords[0]), np.array(m.coords[0])
                        dd = np.linalg.norm(qv - mv)
                        if dd < 1e-9:
                            continue
                        n = (qv - mv) / dd
                        cuts.append(('edge', (a, n, qv, wa), ('edge', po.bands[bi]['net'], tuple(np.round(qv, 1)))))
                    continue
                q = nearest_points(ring, g)[0]
                m = nearest_points(g, q)[0]
                qv, mv = np.array(q.coords[0]), np.array(m.coords[0])
                dd = np.linalg.norm(mv - qv)
                inside = pr.contains(m) or reg.distance(m) < 1e-9
                if not inside:
                    nviol += 1
                if dd < 1e-9:
                    continue
                n = (mv - qv) / dd if inside else (qv - mv) / dd
                fixed = [p for p in (self.P[bi][i], self.P[bi][i + 1]) if p[0] < 0 or p[0] in self.end_vars]
                if inside and len(fixed) == 1:
                    tq = tangent_from(fixed[0][1], pa2 if fixed[0] is self.P[bi][i] else pa1, ring, qv)
                    if tq is not None:
                        n, qv = tq
                cuts.append(('edge', (a, n, qv, wa), ('edge', po.bands[bi]['net'], tuple(np.round(qv, 1)))))
        return cuts, nviol

    def rings(self, net, w, k, reg, chord):
        key = (net, round(w, 3), round(k, 3), chord)
        if key not in self._rings:
            polys = getattr(reg, 'geoms', [reg])
            rs = [r for p in polys for r in [p.exterior, *p.interiors]]
            self._rings[key] = (rs, STRtree(rs))
        return self._rings[key]

    def straighten(self, t):
        """Cutting plane on true length: each segment's current direction
        joins its length rows, so a straight line is strictly shortest."""
        C = self.coords(t)
        for si, (bi, i, *_) in enumerate(self.segs):
            d = C[bi][i + 1] - C[bi][i]
            L = np.linalg.norm(d)
            if L > 1e-6:
                a0 = math.atan2(d[1], d[0])
                self.ldirs[si] = [np.array([math.cos(a0 + da), math.sin(a0 + da)]) for da in FAN]

    def export(self, t, w, kk):
        po = self.po
        C = self.coords(t)
        for bi, b in enumerate(po.bands):
            b['els'], b['ew'], b['ek'] = [], [], []
        for si, (bi, i, cap, lo, k) in enumerate(self.segs):
            p, q = C[bi][i], C[bi][i + 1]
            if np.linalg.norm(q - p) < 1e-6:
                continue
            b = po.bands[bi]
            b['els'].append(['L', p, q]); b['ew'].append(float(w[si])); b['ek'].append(float(kk[si]))


def tangent(q, c, r, turn):
    """Point where a line from q touches circle (c, r) on the side a track
    turning in direction turn (+1 left / -1 right) wraps it."""
    d = q - c
    L = np.linalg.norm(d)
    if L <= r + 1e-6:
        return None
    a = math.atan2(d[1], d[0])
    b = math.acos(r / L)
    return a - turn * b


def edge_corner(po, si):
    """Turn of the Edge.Cuts outline at an edge site, over 1 unit either side."""
    if si not in po.corners:
        p = Point(po.S[si].c)
        rings = [po.sleeves.free.exterior] + list(po.sleeves.free.interiors)
        ring = LineString(min(rings, key=lambda r: r.distance(p)).coords)
        s = ring.project(p)
        a, m, b = (np.array(ring.interpolate((s + d) % ring.length).coords[0]) for d in (-1.0, 0.0, 1.0))
        u, v = m - a, b - m
        po.corners[si] = abs(math.atan2(cross(u, v), u @ v))
    return po.corners[si]


def fit_arcs(J, t, w, kk):
    """Each run of crossings on rays about one vertex becomes an arc
    about that site's centre, joined by tangent lines; a run whose tangents
    do not fit stays as it is."""
    po = J.po
    C = J.coords(t)
    sid = {}
    for si, (bi, i, *_) in enumerate(J.segs):
        sid[(bi, i)] = si
    geo = [LineString([C[bi][i], C[bi][i + 1]]) for bi, i, *_ in J.segs]
    tree = STRtree(geo)

    def clear(bi, pieces, wa, ka):
        """Do the new pieces keep clear of other nets' tracks and obstacles?"""
        net = po.bands[bi]['net']
        reg, pr = po.allowed(net, wa, ka)
        for g in pieces:
            if not pr.contains(g):
                return False
            for o in tree.query(g.buffer(wa / 2 + RULES.clearance + RULES.extra_max + 1.0)):
                bj = J.segs[o][0]
                if po.bands[bj]['net'] == net:
                    continue
                if g.distance(geo[o]) < wa / 2 + min(ka, kk[o]) + J.extra(bi, bj) + w[o] / 2 - 1e-3:
                    return False
        return True

    for bi, b in enumerate(po.bands):
        pts, X = J.P[bi], C[bi]
        keys = [J.key_of(p[0]).key if p[0] >= 0 and p[0] not in J.aux else None for p in pts]
        n = len(pts)
        els, ew, ek = [], [], []
        i = 0
        cur = X[0]
        while i < n - 1:
            k = keys[i + 1] if i + 1 < n else None
            run = []
            if k is not None and k[0] == 'r':
                j = i + 1
                while j < n - 1 and keys[j] is not None and keys[j][0] == 'r' and keys[j][1] == k[1]:
                    run.append(j)
                    j += 1
            arc = None
            if len(run) >= 2 and run[-1] + 1 < n:
                c = J.po.S[k[1]].c
                r = max(np.linalg.norm(X[m] - c) for m in run)
                q0, q1 = cur, X[run[-1] + 1]
                turn = 1.0 if cross(X[run[0]] - q0, X[run[-1]] - X[run[0]]) > 0 else -1.0
                a_in = tangent(q0, c, r, -turn)
                a_out = tangent(q1, c, r, turn)
                if a_in is not None and a_out is not None:
                    sw = (a_out - a_in) % (2 * math.pi)
                    if turn < 0:
                        sw -= 2 * math.pi
                    segs_ = [sid[(bi, m)] for m in range(i, run[-1] + 1)]
                    wa_ = float(min(w[x] for x in segs_))
                    ka_ = float(min(kk[x] for x in segs_))
                    poly = [q0] + [X[m] for m in run] + [q1]
                    hd = [math.atan2(*(poly[m + 1] - poly[m])[::-1]) for m in range(len(poly) - 1)]
                    pturn = sum((hd[m + 1] - hd[m] + math.pi) % (2 * math.pi) - math.pi for m in range(len(hd) - 1))
                    real = J.po.S[k[1]].kind != 'edge' or edge_corner(J.po, k[1]) > math.radians(10)
                    if real and abs(sw - pturn) < math.radians(5) and abs(sw) < math.pi * 1.5 and r >= wa_:
                        p_in = c + r * np.array([math.cos(a_in), math.sin(a_in)])
                        p_out = c + r * np.array([math.cos(a_in + sw), math.sin(a_in + sw)])
                        m_ = max(2, int(abs(sw) * r / 0.2))
                        arc_pts = [c + r * np.array([math.cos(a_in + sw * q / m_), math.sin(a_in + sw * q / m_)])
                                   for q in range(m_ + 1)]
                        pieces = [LineString(arc_pts)]
                        if np.linalg.norm(p_in - q0) > 1e-6:
                            pieces.append(LineString([q0, p_in]))
                        if np.linalg.norm(q1 - p_out) > 1e-6:
                            pieces.append(LineString([p_out, q1]))
                        if clear(bi, pieces, wa_, ka_):
                            arc = (c, r, a_in, sw)
            if arc is None:
                si = sid[(bi, i)]
                if np.linalg.norm(X[i + 1] - cur) > 1e-6:
                    els.append(['L', cur, X[i + 1]]); ew.append(float(w[si])); ek.append(float(kk[si]))
                cur = X[i + 1]
                i += 1
                continue
            c, r, a_in, sw = arc
            segs_ = [sid[(bi, m)] for m in range(i, run[-1] + 1)]
            wa, ka = float(min(w[x] for x in segs_)), float(min(kk[x] for x in segs_))
            p_in = c + r * np.array([math.cos(a_in), math.sin(a_in)])
            p_out = c + r * np.array([math.cos(a_in + sw), math.sin(a_in + sw)])
            if np.linalg.norm(p_in - cur) > 1e-6:
                els.append(['L', cur, p_in]); ew.append(wa); ek.append(ka)
            els.append(['A', c, r, a_in, sw, ('v', k[1])]); ew.append(wa); ek.append(ka)
            cur = p_out
            i = run[-1]
            # next segment starts from the arc's end toward the point after the run
        if np.linalg.norm(X[-1] - cur) > 1e-6:
            si = sid[(bi, n - 2)]
            els.append(['L', cur, X[-1]]); ew.append(float(w[si])); ek.append(float(kk[si]))
        b['els'], b['ew'], b['ek'] = els, ew, ek


def drill_of(po, ref, num):
    """Hole of a plated pad, or 0."""
    return max((p.get('drill') or 0 for p in po.B['pads']
                if not p['npth'] and p.get('ref') == ref and str(p.get('num')) == str(num)), default=0)


def ring_hole(po, c):
    """Radius of the unplated hole at the centre of a ring, or None."""
    return min((p['drill'] / 2 for p in po.B['pads']
                if p['npth'] and np.linalg.norm(np.array(p['pos']) - c) < 0.1), default=None)


def slides(po, st):
    """Cutout contacts and rings take a track end anywhere along them; on
    any other pad it is at the centre."""
    s = st[1]
    return s.kind == 'cutout' or (s.kind == 'ring' and not drill_of(po, s.ref, st[2])
                                  and ring_hole(po, s.c) is not None)


def aim_ends(po, J, t, follow=False):
    """A pad end sits on the pad toward where the track now goes (its first
    crossing, or the other end), so the first segment never crosses the pad's
    own hole or opening. With follow, a cutout end takes the point of its
    contact nearest where the program moved it, and its variable is set up
    again along the contact there."""
    for bi, b in enumerate(po.bands):
        pts = J.P[bi]
        for e in (0, 1):
            kind = b['ends'][e]
            if kind[0] != 'pad' or kind[1].kind == 'finger':
                continue
            ev = J.ends.get((bi, e))
            if follow and ev is not None and ev[1] is not None and len(pad_points(po, bi, e)):
                cand = pad_points(po, bi, e)
                here = J.xy(ev, t)
                p = cand[np.argmin(np.linalg.norm(cand - here, axis=1))]
                b['p0' if e == 0 else 'p1'] = p
                slide(po, J, t, bi, e, p)
                continue
            seq = pts if e == 0 else pts[::-1]
            nxt = next((J.xy(p, t) for p in seq[1:] if p[0] >= 0), None)
            if nxt is None:
                o = b['ends'][1 - e]
                nxt = np.asarray(o[1].c if o[0] == 'pad' and o[1].kind != 'finger' else J.xy(seq[-1], t), float)
            cand = pad_points(po, bi, e)
            nxt = np.asarray(nxt, float)
            if len(cand):
                reg = po.allowed(b['net'], b['cap'], RULES.clearance, 0.0 if ev is not None else CHORD)[0]
                lines = shapely.linestrings(np.stack([cand, np.broadcast_to(nxt, cand.shape)], axis=1))
                out = shapely.length(shapely.difference(lines, reg))
                d = np.linalg.norm(cand - nxt, axis=1)
                p = cand[np.lexsort((d, np.round(out, 2)))[0]]
            else:
                p = po.sleeves.end_point(b, e, toward=nxt)
            b['p0' if e == 0 else 'p1'] = p
            if ev is not None and len(cand):
                slide(po, J, t, bi, e, p)
    J.P = {bi: J.points(bi) for bi in range(len(po.bands))}


def slide(po, J, t, bi, e, p):
    """Cutout or ring end variable at p: along the contact's local direction, bounded
    by the contact and by the trust distance."""
    v = J.ends[(bi, e)][0]
    cand = pad_points(po, bi, e)
    near = cand[np.linalg.norm(cand - p, axis=1) < 1.0]
    u = np.zeros(2)
    lo = hi = 0.0
    if len(near) >= 3:
        u = np.linalg.svd(near - near.mean(axis=0), full_matrices=False)[2][0]
        reach = cand[np.linalg.norm(cand - p, axis=1) < 1.5]
        s = (reach - p) @ u
        lo, hi = max(float(s.min()), -TRUST), min(float(s.max()), TRUST)
    J.ends[(bi, e)] = (v, np.asarray(p, float), u)
    J.bounds[v] = (min(lo, 0.0), max(hi, 0.0))
    t[v] = 0.0
    po.pos[(('end', bi, e), bi)] = 0.0


def pad_points(po, bi, e):
    """Points of the band's own pad where its end disc keeps the
    clearance from Edge.Cuts, holes and other nets' copper."""
    key = (bi, e)
    if key in po.pad_points:
        return po.pad_points[key]
    b = po.bands[bi]
    s, num = b['ends'][e][1], b['ends'][e][2]
    polys = [Polygon(pl) for p in po.B['pads'] if p.get('ref') == s.ref and str(p.get('num')) == str(num)
             for pl in p.get('poly', [])]
    out = []
    if polys:
        reg, pr = po.allowed(b['net'], b['cap'], RULES.clearance)
        pad = unary_union(polys)
        c = np.asarray(s.c, float)
        if s.kind == 'ring' and not slides(po, b['ends'][e]):
            po.pad_points[key] = c.reshape(1, 2)
            return po.pad_points[key]
        if s.kind == 'ring':
            # wholly on the ring, or against the hole's clearance where the ring is narrower
            h = b['cap'] / 2
            rad = np.linalg.norm(shapely.get_coordinates(pad) - c, axis=1)
            hole = ring_hole(po, c)
            reg0 = po.allowed(b['net'], b['cap'], RULES.clearance, 0.0)[0]
            r0 = hole + RULES.clearance + h
            for r in np.arange(r0, max(r0, rad.max() - h) + 1e-6, 0.1):
                a = np.arange(0.0, 2 * math.pi, 0.1 / r)
                q = c + r * np.c_[np.cos(a), np.sin(a)]
                out += q[shapely.distance(reg0, shapely.points(q)) < 1e-3].tolist()
            po.pad_points[key] = np.array(out, float).reshape(-1, 2)
            return po.pad_points[key]
        if s.kind == 'cutout':
            # the round end starts at the contact's inner edge, so what does
            # not fit on the contact pokes out on the side away from the opening
            h = b['cap'] / 2
            rad = np.linalg.norm(shapely.get_coordinates(pad) - c, axis=1)
            r0 = rad.min() + h + 0.005
            fat = pad.buffer(max(0.0, r0 + h - rad.max()) + 0.03)
            reg0 = po.allowed(b['net'], b['cap'], RULES.clearance, 0.0)[0]
            for r in np.arange(r0, max(r0, rad.max() - h) + 1e-6, 0.1):
                for a in np.arange(0.0, 2 * math.pi, 0.1 / r):
                    q = Point(c[0] + r * math.cos(a), c[1] + r * math.sin(a))
                    if fat.contains(q.buffer(h)) and reg0.distance(q) < 5e-4:
                        out.append((q.x, q.y))
            po.pad_points[key] = np.array(out, float).reshape(-1, 2)
            return po.pad_points[key]
        x0, y0, x1, y1 = pad.bounds
        for x in np.arange(x0, x1 + 1e-9, 0.1):
            for y in np.arange(y0, y1 + 1e-9, 0.1):
                q = Point(x, y)
                if pad.contains(q) and pr.contains(q):
                    out.append((x, y))
    po.pad_points[key] = np.array(out, float).reshape(-1, 2)
    return po.pad_points[key]


def el_geom(e):
    if e[0] == 'L':
        return LineString([e[1], e[2]])
    c, r, a0, sw = e[1], e[2], e[3], e[4]
    m = max(2, int(abs(sw) * r / 0.1))
    return LineString([(c[0] + r * math.cos(a0 + sw * q / m), c[1] + r * math.sin(a0 + sw * q / m))
                       for q in range(m + 1)])


def restore(po, avoid=()):
    """After placement every part of a narrowed piece takes the widest
    width that keeps clear there, so a neck covers only its bottleneck. Samples
    within 2 units of a point in avoid keep their width."""
    av = np.asarray(avoid, float).reshape(-1, 2)
    E = [(bi, j) for bi, b in enumerate(po.bands) for j in range(len(b['els']))]
    geo = [el_geom(po.bands[bi]['els'][j]) for bi, j in E]
    wmax = [po.bands[bi]['ew'][j] for bi, j in E]
    tree = STRtree(geo)
    plan = {}
    for q in sorted(range(len(E)), key=lambda q: -geo[q].length):
        bi, j = E[q]
        b = po.bands[bi]
        e, w, g = b['els'][j], b['ew'][j], geo[q]
        ups = [c for c in RULES.widths if w + 1e-6 < c <= b['cap'] + 1e-6]
        if not ups or g.length < 1e-6:
            continue
        s = np.linspace(0.0, g.length, max(2, int(g.length / 0.1) + 1))
        pts = shapely.line_interpolate_point(g, s)
        level = np.full(len(s), w)
        near = [o for o in tree.query(g.buffer(max(ups) / 2 + RULES.clearance + RULES.extra_max + 2.0))
                if po.bands[E[o][0]]['net'] != b['net']]
        for c in sorted(ups):
            reg, _ = po.allowed(b['net'], c, RULES.clearance)
            shapely.prepare(reg)
            ok = shapely.contains(reg, pts) | (shapely.distance(reg, pts) < 1e-9)
            for o in near:
                x = RULES.extra(b['net'], po.bands[E[o][0]]['net'])
                ok &= shapely.distance(geo[o], pts) >= c / 2 + RULES.clearance + x + wmax[o] / 2 - 1e-3
            level[ok] = c
        if len(av):
            xy = shapely.get_coordinates(pts)
            level[(np.linalg.norm(xy[:, None, :] - av[None], axis=2) < 2.0).any(axis=1)] = w
        if e[0] == 'A':
            level[:] = level.min()
        # a stretch shorter than RESTORE_MIN takes the narrower of its neighbours
        while True:
            cuts = [0] + [i for i in range(1, len(s)) if level[i] != level[i - 1]] + [len(s)]
            short = [(a, z) for a, z in zip(cuts, cuts[1:])
                     if s[z - 1] - s[a] < RESTORE_MIN and not (a == 0 and z == len(s))
                     and level[a] > min(level[a - 1] if a else 9, level[z] if z < len(s) else 9)]
            if not short:
                break
            for a, z in short:
                level[a:z] = min(level[a - 1] if a else 9, level[z] if z < len(s) else 9)
        if level.max() <= w + 1e-6:
            continue
        plan[q] = (s, level)
        wmax[q] = float(level.max())
    qof = {E[q]: q for q in plan}
    for bi, b in enumerate(po.bands):
        els, ew, ek = [], [], []
        for j, e in enumerate(b['els']):
            q = qof.get((bi, j))
            if q is None or e[0] == 'A':
                els.append(e)
                ew.append(plan[q][1][0] if q is not None else b['ew'][j])
                ek.append(RULES.clearance if q is not None else b['ek'][j])
                continue
            s, level = plan[q]
            p, r = np.asarray(e[1], float), np.asarray(e[2], float)
            L = s[-1]
            cuts = [0] + [i for i in range(1, len(s)) if level[i] != level[i - 1]] + [len(s)]
            for a, z in zip(cuts, cuts[1:]):
                s0 = 0.0 if a == 0 else (s[a - 1] + s[a]) / 2
                s1 = L if z == len(s) else (s[z - 1] + s[z]) / 2
                els.append(['L', p + (r - p) * s0 / L, p + (r - p) * s1 / L])
                ew.append(float(level[a]))
                ek.append(RULES.clearance if level[a] > b['ew'][j] + 1e-6 else b['ek'][j])
        b['els'], b['ew'], b['ek'] = els, ew, ek
    return len(plan)


def settle_necks(po):
    """A track is either full width or in a neck, and a neck has one
    width along its whole length, that of its tightest point. A full stretch
    shorter than NECK_GAP between necks joins them unless it ends on a pad.
    Only narrows."""
    n = 0
    for b in po.bands:
        lens = np.array([el_geom(e).length for e in b['els']])
        w = np.array(b['ew'], float)
        m = len(w)
        keep = w >= b['cap'] - 1e-6
        a = 0
        while a < m:
            z = a
            while z < m and keep[z] == keep[a]:
                z += 1
            pad = (a == 0 and b['ends'][0][0] == 'pad') or (z == m and b['ends'][1][0] == 'pad')
            if keep[a] and not pad and (a or z < m) and lens[a:z].sum() < RULES.neck_gap:
                keep[a:z] = False
            a = z
        a = 0
        while a < m:
            z = a
            while z < m and keep[z] == keep[a]:
                z += 1
            if not keep[a]:
                n += int((w[a:z] > w[a:z].min() + 1e-6).any())
                w[a:z] = w[a:z].min()
            a = z
        b['ew'] = [float(x) for x in w]
    return n


def el_json(e):
    if e[0] == 'L':
        return ['L', list(map(float, e[1])), list(map(float, e[2]))]
    return ['A', list(map(float, e[1])), float(e[2]), float(e[3]), float(e[4])]


def snap(w, segs):
    out = np.array(w, float)
    for si, (bi, i, cap, lo, k) in enumerate(segs):
        c = [x for x in RULES.widths if x <= w[si] + 1e-6 and x >= lo - 1e-9]
        out[si] = max(c) if c else lo
    return out


def place(B, T, rounds=10):
    """Crossing positions, widths and clearances of every track of topology T."""
    t0 = time.time()
    po = Portals(B, T)
    po.init_positions()
    J = Joint(po)
    J.build()
    print(f'{J.nx} crossings, {J.ns} segments, {len(J.bad_bounds)} closed static portals, '
          f'{time.time() - t0:.0f} s', flush=True)
    t = np.array([po.pos[k] for k in sorted(J.var, key=J.var.get)])
    aim_ends(po, J, t)
    w = np.array([s[2] for s in J.segs])
    kk = np.array([s[4] for s in J.segs])
    trust, prev = TRUST, None
    sl = []
    for phase in ('free', 'fixed'):
        if phase == 'fixed':
            w = snap(w, J.segs)
            kk = np.where(kk < np.array([s[4] for s in J.segs]) - 1e-3, RULES.clearance_reduced, kk)
            trust, prev = TRUST, None
        vtr, last = np.full(len(t), TRUST), np.zeros(len(t))
        for rnd in range(rounds):
            C = J.coords(t)
            seglen = np.array([np.linalg.norm(C[bi][i + 1] - C[bi][i]) for bi, i, *_ in J.segs])
            J.cut_list, nviol = J.make_cuts(t, w, kk)
            J.straighten(t)
            if prev is not None:
                trust = max(TRUST_MIN, trust * 0.5) if nviol > prev else min(TRUST, trust * 1.5)
            prev = nviol
            t_new, w_new, kk, length, sl = J.solve(t, w, kk, np.minimum(vtr, trust), phase == 'fixed', seglen)
            step = t_new - t
            move = float(np.abs(step).max())
            # a crossing whose step reverses is oscillating: halve its own trust
            flip = step * last < -1e-9
            vtr = np.where(flip, np.maximum(TRUST_MIN, vtr * 0.5), np.minimum(TRUST, vtr * 1.2))
            last = step
            t, w = t_new, w_new
            for (key, bi), v in J.var.items():
                po.pos[(key, bi)] = t[v]
            J.P = {bi: J.points(bi) for bi in range(len(po.bands))}
            aim_ends(po, J, t, follow=True)
            if phase == 'free' and rnd in BEND_ROUNDS and J.add_bends(t):
                t = np.concatenate([t, [0.0] * (J.nx - len(t))])
                for (key, bi), v in J.var.items():
                    t[v] = po.pos[(key, bi)]
                aim_ends(po, J, t, follow=True)
                w = np.array([s[2] for s in J.segs])
                kk = np.array([s[4] for s in J.segs])
                vtr, last, prev = np.full(len(t), TRUST), np.zeros(len(t)), None
                print(f'{phase} {rnd}: bend points added, {J.nx} crossings', flush=True)
                continue
            kinds = Counter(s[0][0] for s in sl)
            necked = int(sum(w < np.array([s[2] for s in J.segs]) - 1e-3))
            reduced = int(sum(kk < np.array([s[4] for s in J.segs]) - 1e-3))
            print(f'{phase} {rnd}: {len(J.cut_list)} cuts, {nviol} violations before, length {length:.0f}, '
                  f'{necked} necked, {reduced} at reduced clearance, slack {dict(kinds)} {sum(v for _, v in sl):.2f}, '
                  f'move {move:.3f} (trust {trust:.2f}, {int(flip.sum())} damped), '
                  f'{time.time() - t0:.0f} s', flush=True)
            if nviol == 0 and move < 0.01:
                break
    J.export(t, w, kk)
    viol = po.sleeves.check()
    print(len(viol), 'violations', dict(Counter(v[0] for v in viol)))
    fit_arcs(J, t, w, kk)
    viol = po.sleeves.check()
    print('with arcs:', len(viol), 'violations', dict(Counter(v[0] for v in viol)),
          sum(e[0] == 'A' for b in po.bands for e in b['els']), 'arcs')
    # restore never adds a violation: widening near a new one is backed out
    keep = [(list(b['els']), list(b['ew']), list(b['ek'])) for b in po.bands]

    def loc(vs):
        """(x, y, distance) of each violation with a place."""
        return np.array([json.loads(str(v[4])) + [float(v[3]) if v[3] is not None else 0.0]
                         for v in vs if str(v[4]).startswith('[')], float).reshape(-1, 3)

    def worse(p, before):
        near = before[np.linalg.norm(before[:, :2] - p[:2], axis=1) < 1.0] if len(before) else before
        return not len(near) or near[:, 2].min() > p[2] + 1e-3

    before, avoid = loc(viol), []
    for _ in range(5):
        for b, (els, ew, ek) in zip(po.bands, keep):
            b['els'], b['ew'], b['ek'] = list(els), list(ew), list(ek)
        nres = restore(po, avoid)
        viol = po.sleeves.check()
        new = [p[:2] for p in loc(viol) if worse(p, before)]
        print('restore widened', nres, 'pieces:', len(viol), 'violations,', len(new), 'new', flush=True)
        if not new:
            break
        avoid += new
    print('settled', settle_necks(po), 'short wide stretches')
    viol = po.sleeves.check()
    print('final:', len(viol), 'violations', dict(Counter(v[0] for v in viol)), flush=True)
    print('widths', dict(Counter(np.round(w, 2))))
    for s, v in sorted(sl, key=lambda x: -x[1])[:30]:
        print('  slack', round(v, 3), s)
    return {'violations': [list(map(str, v)) for v in viol],
            'bands': [{'net': b['net'], 'els': [el_json(e) for e in b['els']], 'w': b['ew'], 'k': b['ek']}
                      for b in po.sleeves.bands]}
