"""Open up the bends of a placed layout.

All tracks are relaxed together, so that curvature above that of the bend
radius is as small as the clearances allow. Finger exits stay where they are;
other pad ends and fork junctions may slide along their copper.
"""
import time
from collections import Counter

import numpy as np
import shapely
from scipy.optimize import linprog
from scipy.sparse import coo_matrix
from shapely.geometry import Polygon
from shapely.strtree import STRtree

from .config import RULES
from .place import el_geom, el_json, pad_points, settle_necks
from .portals import CHORD, Portals

STEP = 0.5            # node spacing
RADII = (25.0, 16.0, 10.0, 7.0, 5.0, 3.5, 2.5, 1.8, 1.3, 1.0, 0.7)
LEAD = 0.6            # straight run kept at a finger
STIFF = 60.0          # square units, bending against length
SLACK = 1e3
TIGHT = 300.0         # per 1/unit of curvature beyond the tightest bend allowed
TRUST = 0.5
REACH = 1.5           # pairs closer than clearance + REACH get a row
FORK_RUN = 3.0        # length over which a branch turns onto its parent
LAZY = 0.06           # 1/unit, how far ahead of the present curvature bending rows are kept
GUARD = 0.01          # room for the chord between nodes
WIDER = 0.1           # step in which necks are opened up
BLAME = (3.0, 6.0, 15.0)
FORK_PAD = 4.0        # a fork keeps this far along its parent from the parent's pad


def knots(radius):
    return 1 / np.array([radius] + [r for r in RADII if r < radius - 1e-6])


def resample(b):
    """Nodes every STEP or so along the band, with the width at each."""
    g = [el_geom(e) for e in b['els']]
    P = np.vstack([shapely.get_coordinates(g[0])[:1]] + [shapely.get_coordinates(x)[1:] for x in g])
    line = shapely.linestrings(P)
    ends = np.cumsum([x.length for x in g])
    n = max(2, int(round(line.length / STEP)))
    s = np.linspace(0, line.length, n + 1)
    X = shapely.get_coordinates(shapely.line_interpolate_point(line, s))
    W = np.array(b['ew'])[np.minimum(np.searchsorted(ends, (s[1:] + s[:-1]) / 2), len(g) - 1)]
    return X, W


def normals(X):
    d = np.gradient(X, axis=0)
    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
    return np.c_[-d[:, 1], d[:, 0]]


def curvature(X):
    a, b = X[1:-1] - X[:-2], X[2:] - X[1:-1]
    turn = np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(axis=1))
    return turn / ((np.linalg.norm(a, axis=1) + np.linalg.norm(b, axis=1)) / 2)


def refork(po):
    """A fork may sit anywhere on its parent: the parent drops the vertex
    placement forced on it, and the branch meets it at the nearest clear point."""
    n = 0
    for b in po.bands:
        for e in (0, 1):
            if b['ends'][e][0] != 'fork':
                continue
            par, net = b['ends'][e][1], b['net']
            j = np.asarray(b['els'][-1 if e else 0][2 if e else 1], float)
            E = par['els']
            for q in range(len(E) - 1):
                if E[q][0] == E[q + 1][0] == 'L' and np.linalg.norm(E[q][2] - j) < 1e-6:
                    a, c = E[q][1], E[q + 1][2]
                    w = min(par['ew'][q], par['ew'][q + 1])
                    over = np.linalg.norm(j - a) + np.linalg.norm(c - j) - np.linalg.norm(c - a)
                    if over > 0.02 and po.allowed(net, w, RULES.clearance)[1].contains(shapely.linestrings([a, c])):
                        E[q:q + 2] = [['L', a, c]]
                        par['ew'][q:q + 2] = [w]
                        par['ek'][q:q + 2] = [min(par['ek'][q:q + 2])]
                        n += 1
                    break
            line = shapely.linestrings(np.vstack([shapely.get_coordinates(el_geom(x)) for x in E]))
            el = b['els'][-1 if e else 0]
            if el[0] != 'L':
                continue
            o = np.asarray(el[1 if e else 2], float)
            s = np.arange(0, line.length, 0.1)
            cand = shapely.get_coordinates(shapely.line_interpolate_point(line, s))
            d = np.linalg.norm(cand - o, axis=1)
            ok = np.argsort(d)[:400]
            runs = shapely.linestrings(np.stack([np.broadcast_to(o, (len(ok), 2)), cand[ok]], axis=1))
            reg = po.allowed(net, b['ew'][-1 if e else 0], RULES.clearance)[0]
            clear = shapely.length(shapely.difference(runs, reg)) < 1e-6
            q = cand[ok[np.argmax(clear)]] if clear.any() else cand[np.argmin(np.linalg.norm(cand - j, axis=1))]
            el[2 if e else 1] = q
    return n


def extras(a, b):
    """RULES.extra for arrays of net names."""
    if not RULES.extra_max:
        return np.zeros(len(a))
    own = {n: RULES.own_extra(n) for n in {*a, *b}}
    x, y = (np.array([own[n] for n in q]) for q in (a, b))
    return np.where(a == b, 0.0, np.maximum(x, y))


def onset(pin):
    """Factor per inner node: where a fixed straight run ends, the node sees
    only half the turn of the curve that starts there."""
    fixed = pin[:-1] & pin[1:]
    return np.where(fixed[:-1] != fixed[1:], 2.0, 1.0)


def bend_radius(X, pin):
    """Per segment, the radius of the tighter bend at its two ends, measured
    over three nodes so that one uneven node does not count."""
    k = np.r_[0.0, 0.0, np.abs(curvature(X)) * onset(pin), 0.0, 0.0]
    k = (k[:-2] + 2 * k[1:-1] + k[2:]) / 4
    return 1 / np.maximum(np.maximum(k[:-1], k[1:]), 1e-9)


class Flow:
    def __init__(self, po):
        self.po, self.knots = po, knots(RULES.bend_radius)
        self.X, self.W = zip(*(resample(b) for b in po.bands))
        self.X, self.W = list(self.X), list(self.W)
        self.off = np.cumsum([0] + [len(x) for x in self.X])
        self.net = [b['net'] for b in po.bands]
        self.pin = [np.zeros(len(x), bool) for x in self.X]
        self.forks = []
        self.run = FORK_RUN
        self.hold = None
        self.track_w = None       # widths that limit bends, when W holds teardrops
        for bi, b in enumerate(po.bands):
            s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(self.X[bi], axis=0), axis=1))]
            for e in (0, 1):
                end = b['ends'][e]
                self.pin[bi][-1 if e else 0] = end[0] != 'fork'
                if end[0] == 'pad' and end[1].kind == 'finger':
                    self.pin[bi][(s[-1] - s if e else s) < LEAD] = True
                if end[0] == 'fork':
                    par = next(i for i, x in enumerate(po.bands) if x is end[1])
                    self.forks.append((bi, e, par))

    def follow(self):
        """Branches meet their moved parents again, at the point nearest the
        branch FORK_RUN before its end, so a fork settles into a T."""
        for bi, e, par in self.forks:
            x = self.X[bi][::-1] if e else self.X[bi]
            s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(x, axis=0), axis=1))]
            m = min(int(np.searchsorted(s, self.run)), len(x) - 1)
            line = shapely.linestrings(self.X[par])
            reg = self.po.allowed(self.net[bi], self.W[bi][-1 if e else 0], RULES.clearance)[0]
            for o in (x[m], x[0]):
                at = float(shapely.line_locate_point(line, shapely.points(o)))
                pe = self.po.bands[par]['ends']
                lo, hi = ((FORK_PAD if pe[0][0] == 'pad' else 0.0),
                          line.length - (FORK_PAD if pe[1][0] == 'pad' else 0.0))
                if lo < hi:
                    at = min(max(at, lo), hi)
                q = shapely.get_coordinates(shapely.line_interpolate_point(line, at))[0]
                if shapely.length(shapely.difference(shapely.linestrings([q, x[m]]), reg)) < 1e-6:
                    break
            y = np.vstack([q, x[m:]]) if m < len(x) - 1 or m == 0 else np.vstack([q, x[-1]])
            ln = shapely.linestrings(y)
            y = shapely.get_coordinates(shapely.line_interpolate_point(ln, np.linspace(0, ln.length, len(x))))
            keep = self.pin[bi][::-1] if e else self.pin[bi]
            k = np.nonzero(keep[1:])[0]
            if len(k) and k[0] + 1 < len(x) - 1:      # fixed finger run at the far end
                ln = shapely.linestrings(np.vstack([q, x[m:k[0] + 2]]))
                y = np.vstack([shapely.get_coordinates(shapely.line_interpolate_point(
                    ln, np.linspace(0, ln.length, k[0] + 2))), x[k[0] + 2:]])
            self.X[bi] = y[::-1].copy() if e else y

    def solve(self, trust):
        N = self.off[-1]
        pin = np.concatenate(self.pin)
        if self.hold is not None:
            pin = pin | self.hold
        X = np.vstack(self.X)
        nrm = np.vstack([normals(x) for x in self.X])
        band = np.repeat(np.arange(len(self.X)), np.diff(self.off))
        wn = np.concatenate([np.r_[w[0], np.maximum(w[1:], w[:-1]), w[-1]] for w in self.W])
        R, C, V, rhs, cost, nr = [], [], [], [], [np.zeros(N)], 0

        def add(r, c, v):
            R.append(np.ravel(r)); C.append(np.ravel(c)); V.append(np.ravel(v))

        # bending: piecewise-linear upper bound on curvature squared; length: first order
        mid = np.concatenate([np.arange(self.off[i] + 1, self.off[i + 1] - 1) for i in range(len(self.X))])
        amp = np.concatenate([onset(p) for p in self.pin])
        kap = np.concatenate([curvature(x) for x in self.X]) * amp
        h = (np.linalg.norm(X[mid] - X[mid - 1], axis=1) + np.linalg.norm(X[mid + 1] - X[mid], axis=1)) / 2
        cost[0][mid] -= kap / amp * h
        cl = amp * (nrm[mid - 1] * nrm[mid]).sum(1) / h ** 2
        cr = amp * (nrm[mid + 1] * nrm[mid]).sum(1) / h ** 2
        e = N + np.arange(len(mid))
        cost.append(STIFF * h)
        for lo, hi in zip(self.knots, np.r_[self.knots[1:], 2 * self.knots[-1]]):
            m, q = lo + hi, -lo * hi      # chord of k^2 between knots
            for sg in (1.0, -1.0):
                r = nr + np.arange(len(mid)); nr += len(mid)
                add(r, mid - 1, sg * m * cl); add(r, mid + 1, sg * m * cr)
                add(r, mid, -2 * amp * sg * m / h ** 2); add(r, e, -np.ones(len(mid)))
                rhs.append(-q - self.knots[0] ** 2 - sg * m * kap)
        nv = N + len(mid)
        # a branch leaves its parent square: the bend at the junction costs as any other
        for bi, e, par in self.forks:
            x = self.X[bi]
            j, i1 = (self.off[bi + 1] - 1, self.off[bi + 1] - 2) if e else (self.off[bi], self.off[bi] + 1)
            q = X[j]
            k = int(np.argmin(np.linalg.norm(self.X[par] - q, axis=1)))
            out = normals(self.X[par])[k]
            m = min(6, len(x) - 1)
            if out @ ((x[-1 - m] if e else x[m]) - q) < 0:
                out = -out
            h1 = np.linalg.norm(X[i1] - q)
            g = q - h1 * out
            k0 = float(curvature(np.array([X[i1], q, g] if e else [g, q, X[i1]]))[0])
            c1 = float(nrm[i1] @ nrm[j]) / h1 ** 2
            cost.append(np.array([STIFF * h1]))
            for lo, hi in zip(self.knots, np.r_[self.knots[1:], 2 * self.knots[-1]]):
                s, o = lo + hi, -lo * hi
                for sg in (1.0, -1.0):
                    add([nr] * 3, [i1, j, nv], [sg * s * c1, -sg * s / h1 ** 2, -1.0])
                    rhs.append([-o - self.knots[0] ** 2 - sg * s * k0])
                    nr += 1
            nv += 1
        # no bend tighter than the track is wide
        bw = np.concatenate([np.maximum(w[1:], w[:-1]) for w in (self.track_w or self.W)])
        amp1, lim = amp, 1 / (1.25 * bw)
        on = np.nonzero(np.abs(kap) > 0.3 * lim)[0]
        for sg in (1.0, -1.0):
            rr = nr + np.arange(len(on)); nr += len(on)
            add(rr, mid[on] - 1, sg * cl[on]); add(rr, mid[on] + 1, sg * cr[on])
            add(rr, mid[on], -2 * sg * amp1[on] / h[on] ** 2); add(rr, nv + np.arange(len(on)), -np.ones(len(on)))
            rhs.append(lim[on] - sg * kap[on])
        cost.append(np.full(len(on), TIGHT)); nv += len(on)
        soft = nv
        # clearance to other nets' tracks
        segs = np.concatenate([np.arange(self.off[i], self.off[i + 1] - 1) for i in range(len(self.X))])
        sw = np.concatenate(self.W)
        geo = shapely.linestrings(np.stack([X[segs], X[segs + 1]], axis=1))
        pts = shapely.points(X)
        ia, ib = STRtree(geo).query(pts, predicate='dwithin', distance=max(RULES.widths) + RULES.clearance +
                                    RULES.extra_max + REACH)
        nets = np.array([self.net[i] for i in band])
        ok = nets[ia] != nets[segs[ib]]
        ia, ib = ia[ok], ib[ok]
        need = wn[ia] / 2 + sw[ib] / 2 + RULES.clearance + extras(nets[ia], nets[segs[ib]]) + GUARD
        a, d = X[segs[ib]], X[segs[ib] + 1] - X[segs[ib]]
        f = np.clip(((X[ia] - a) * d).sum(1) / (d * d).sum(1), 0, 1)
        v = X[ia] - a - f[:, None] * d
        dist = np.linalg.norm(v, axis=1)
        ok = (dist < need + REACH) & (dist > 1e-6)
        ia, sb, f, v, dist, need = ia[ok], segs[ib[ok]], f[ok], v[ok], dist[ok], need[ok]
        n = v / dist[:, None]
        r = nr + np.arange(len(ia)); nr += len(ia)
        add(r, ia, -(n * nrm[ia]).sum(1))
        add(r, sb, (1 - f) * (n * nrm[sb]).sum(1)); add(r, sb + 1, f * (n * nrm[sb + 1]).sum(1))
        add(r, nv + np.arange(len(ia)), -np.ones(len(ia)))
        rhs.append(dist - need); cost.append(np.full(len(ia), SLACK)); nv += len(ia)
        # clearance to edges, holes and pads: the free interval along the normal,
        # at the nodes and halfway between them
        i0 = np.r_[np.arange(N), segs]
        i1 = np.r_[np.arange(N), segs + 1]
        Q, M, ww = (X[i0] + X[i1]) / 2, (nrm[i0] + nrm[i1]) / 2, np.r_[wn, sw]
        qn = nets[i0]
        for net, w in sorted(set(zip(qn, ww))):
            idx = np.nonzero((qn == net) & (ww == w) & ~(pin[i0] & pin[i1]))[0]
            lo, hi = self.free_interval(self.po.allowed(net, w, RULES.clearance, CHORD + GUARD)[0], Q[idx], M[idx])
            for lim, sg in ((hi, 1.0), (-lo, -1.0)):
                on = np.nonzero(lim < REACH - 1e-6)[0]
                j = idx[on]
                r = nr + np.arange(len(j)); nr += len(j)
                add(r, i0[j], np.full(len(j), sg / 2)); add(r, i1[j], np.full(len(j), sg / 2))
                add(r, nv + np.arange(len(j)), -np.ones(len(j)))
                rhs.append(lim[on]); cost.append(np.full(len(j), SLACK)); nv += len(j)
        lim = np.where(pin, 0.0, trust)
        A = coo_matrix((np.concatenate(V), (np.concatenate(R), np.concatenate(C))), shape=(nr, nv)).tocsr()
        b_ub, c_all = np.concatenate(rhs), np.concatenate(cost)
        bounds = np.c_[np.r_[-lim, np.zeros(nv - N)], np.r_[lim, np.full(nv - N, np.inf)]]
        # bending rows that cannot matter yet are left out until a solution breaks them
        use = np.ones(nr, bool)
        m, q = len(mid), 0
        for lo in self.knots:
            for sg in (1.0, -1.0):
                use[q:q + m] = sg * kap > lo - LAZY
                q += m
        while True:
            res = linprog(c_all, A_ub=A[use], b_ub=b_ub[use], bounds=bounds, method='highs')
            if res.status:
                raise RuntimeError(res.message)
            late = ~use & (A @ res.x > b_ub + 1e-7)
            if not late.any():
                break
            use |= late
            hot = np.zeros(m, bool)
            hot[np.nonzero(late[:q])[0] % m] = True
            hot = np.convolve(hot, np.ones(9), 'same') > 0.5
            use[:q] |= np.tile(hot, q // m)
        D = res.x[:N]
        for i in range(len(self.X)):
            self.X[i] = self.X[i] + (D[self.off[i]:self.off[i + 1], None] * nrm[self.off[i]:self.off[i + 1]])
        return D, float(res.x[soft:].sum())

    @staticmethod
    def free_interval(reg, Q, M):
        """The part of each normal within REACH that lies in reg and holds the
        point, or else the part nearest to it."""
        lo, hi = np.full(len(Q), -np.inf), np.full(len(Q), np.inf)
        parts, own = shapely.get_parts(
            shapely.intersection(shapely.linestrings(np.stack([Q - REACH * M, Q + REACH * M], axis=1)), reg),
            return_index=True)
        best = np.full(len(Q), np.inf)
        for g, i in zip(parts, own):
            c = shapely.get_coordinates(g)
            if len(c) < 2:
                continue
            t = (c - Q[i]) @ M[i] / (M[i] @ M[i])
            a, b = t.min(), t.max()
            gap = max(a, -b, 0.0)
            if gap < best[i]:
                best[i], lo[i], hi[i] = gap, a, b
        return lo, hi

    def refit(self, widen):
        """Widths on the moved tracks: a segment too close to something takes the next
        narrower class, and with widen each takes the widest that fits."""
        band = np.concatenate([np.full(len(w), i) for i, w in enumerate(self.W)])
        P = np.vstack([x[:-1] for x in self.X])
        geo = shapely.linestrings(np.stack([P, np.vstack([x[1:] for x in self.X])], axis=1))
        w = np.concatenate(self.W)
        net = np.array(self.net)[band]
        cls = sorted(c for c in RULES.widths if c >= RULES.neck_floor)
        bend = np.concatenate([self.bends(i) for i in range(len(self.X))])
        fits = {}
        for c in cls:
            f = np.zeros(len(w), bool)
            for n in set(net):
                m = net == n
                reg = self.po.allowed(n, c, RULES.clearance, 0.0)[0].buffer(1e-3)
                shapely.prepare(reg)
                f[m] = shapely.contains(reg, geo[m])
            fits[c] = f & (bend >= 0.95 * c)
        ia, ib = STRtree(geo).query(geo, predicate='dwithin', distance=max(cls) + RULES.clearance +
                                    RULES.extra_max + GUARD)
        ok = net[ia] != net[ib]
        ia, ib = ia[ok], ib[ok]
        extra = extras(net[ia], net[ib])
        d = shapely.distance(geo[ia], geo[ib]) - extra
        before = w.copy()
        down = lambda x: max([c for c in cls if c < x - 1e-6], default=x)
        for i in range(len(w)):
            while w[i] > cls[0] and not fits.get(w[i], fits[cls[0]])[i]:
                w[i] = down(w[i])
        for a, b, g in sorted(zip(ia, ib, d), key=lambda x: x[2]):
            while g < (w[a] + w[b]) / 2 + RULES.clearance - 1e-3 and max(w[a], w[b]) > cls[0]:
                j = a if w[a] >= w[b] else b
                w[j] = down(w[j])
        if widen:
            near = [[] for _ in w]
            for a, b, g in zip(ia, ib, d):
                near[a].append((b, g))
            for c in cls:       # one step at a time, so neighbours share the room
                for i in np.nonzero(w < c - 1e-6)[0]:
                    if c <= self.po.bands[band[i]]['cap'] + 1e-6 and fits[c][i] and \
                            all(g >= (c + w[b]) / 2 + RULES.clearance for b, g in near[i]):
                        w[i] = c
        self.W = np.split(w, np.cumsum([len(x) for x in self.W])[:-1])
        # necks side by side in a bundle share the narrower width
        U = np.vstack([np.diff(x, axis=0) for x in self.X])
        U /= np.maximum(np.linalg.norm(U, axis=1), 1e-9)[:, None]
        side = np.abs((U[ia] * U[ib]).sum(axis=1)) > np.cos(np.radians(30))
        full = np.array([b['cap'] for b in self.po.bands])[band]
        beside = side & (d < (w[ia] + w[ib]) / 2 + RULES.neck_group_gap)
        for _ in range(30):
            self.export()
            settle_necks(self.po)
            self.W = [np.array(b['ew'], float) for b in self.po.bands]
            w = np.concatenate(self.W)
            both = beside & (w[ia] < full[ia] - 1e-6) & (w[ib] < full[ib] - 1e-6)
            low = w.copy()
            np.minimum.at(low, ia[both], w[ib[both]])
            if (low > w - 1e-6).all():
                break
            self.W = np.split(low, np.cumsum([len(x) for x in self.W])[:-1])
        after = np.concatenate(self.W)
        return int((after < before - 1e-6).sum()), int((after > before + 1e-6).sum())

    def bends(self, i):
        """Bend radius per segment; the fixed straight run at a finger has none."""
        r = bend_radius(self.X[i], self.pin[i])
        r[self.pin[i][:-1] & self.pin[i][1:]] = np.inf
        return r

    def step_back(self):
        """Each width change moves away from its bottleneck by the length of
        its teardrop, so that the flare lies where the full width fits."""
        n = int(round(RULES.teardrop_length / STEP))
        for i, w in enumerate(self.W):
            b, new = self.po.bands[i], w.copy()
            on = np.r_[False, w < b['cap'] - 1e-6, False]
            for a, z in zip(np.nonzero(~on[:-1] & on[1:])[0], np.nonzero(on[:-1] & ~on[1:])[0]):
                keep = [1 if b['ends'][e][0] == 'pad' and b['ends'][e][1].kind == 'finger' else 2 for e in (0, 1)]
                a2 = a if a == 0 else min(a, max(keep[0], a - n))
                z2 = z if z == len(w) else max(z, min(len(w) - keep[1], z + n))
                new[a2:z2] = np.minimum(new[a2:z2], w[a])
            self.W[i] = new
        self.export()
        settle_necks(self.po)
        self.W = [np.array(b['ew'], float) for b in self.po.bands]

    def flares(self):
        """The teardrops of the present necks: (band, place, polygon)."""
        out, n = [], int(round(RULES.teardrop_length / STEP))
        taper = [w.copy() for w in self.W]
        for i, w in enumerate(self.W):
            x = self.X[i]
            own = [Polygon(q) for p in self.po.B['pads'] if p['net'] == self.net[i] for q in p.get('poly', [])]
            cut = np.r_[0, np.nonzero(np.abs(np.diff(w)) > 1e-6)[0] + 1, len(w)]
            for c in range(1, len(cut) - 1):
                k = int(cut[c])
                d = -1 if w[k - 1] < w[k] else 1
                run = (cut[c + 1] - k if d > 0 else k - cut[c - 1]) * STEP
                if run <= max(w[k - 1], w[k]) / 2 or any(g.distance(shapely.points(x[k])) < 1e-6 for g in own):
                    continue        # none is drawn here
                lo, hi = min(w[k - 1], w[k]), max(w[k - 1], w[k])
                parts = []
                for q in range(n):
                    j = k + d * q if d > 0 else k - 1 - q
                    if not 0 <= j < len(w):
                        break
                    v = round(hi - (hi - lo) * q / n, 2)
                    parts.append(shapely.linestrings(x[[j, j + 1]]).buffer(v / 2))
                    taper[i][j] = max(taper[i][j], v)
                out.append((i, x[k].round(1).tolist(), shapely.union_all(parts)))
        return out, taper

    def seat_flares(self):
        """The tracks make room for the teardrops as for any copper."""
        for bi, e, par in self.forks:       # a stub inside its parent takes the parent's width
            x = self.X[bi]
            k = int(np.argmin(np.linalg.norm(self.X[par][:-1] - x[-1 if e else 0], axis=1)))
            if np.linalg.norm(np.diff(x, axis=0), axis=1).sum() < self.W[par][k]:
                self.W[bi] = np.minimum(self.W[bi], self.W[par][k])
        for attempt in range(5):
            self.track_w = keep = self.W
            for _ in range(10 if attempt == 0 else 6):
                self.W = keep
                self.W = self.flares()[1]
                _, sl = self.solve(0.1)
                self.respace(); self.follow()
            self.W, self.track_w = keep, None
            hit = [(int(bi), int(k)) for _, bi, k in zip(*self.broken())]
            groups = [g for g in self.necks() if any(i == bi and a - 1 <= k <= z for i, a, z in g for bi, k in hit)
                      and max(self.W[i][a] for i, a, z in g) > RULES.neck_floor + 1e-6]
            if not groups:
                break
            for g in groups:        # a group is no wider than its bends and teardrops have room for
                for i, a, z in g:
                    self.W[i][a:z] = np.maximum(RULES.neck_floor, np.round(self.W[i][a:z] - WIDER, 1))
                print('   group of %d at %s narrowed to %.1f' % (
                    len(g), self.X[g[0][0]][g[0][1]].round(0).tolist(), self.W[g[0][0]][g[0][1]]), flush=True)
        print(f'teardrops seated, slack {sl:.2f}')

    def flare_check(self):
        fl = self.flares()[0]
        copper = [shapely.union_all([shapely.linestrings(x[[j, j + 1]]).buffer(v / 2) for j, v in enumerate(w)])
                  for x, w in zip(self.X, self.W)]
        bad = []
        for i, at, g in fl:
            regions = self.po.allowed(self.net[i], 0.0, RULES.clearance, 0.0)[0].buffer(2e-3)
            over = shapely.difference(g, regions).area
            extra = [RULES.extra(self.net[i], n) for n in self.net]
            near = min([(g.distance(c) - extra[j], self.net[j])
                        for j, c in enumerate(copper) if self.net[j] != self.net[i]] +
                       [(g.distance(h) - extra[j], self.net[j] + ' flare')
                        for j, _, h in fl if self.net[j] != self.net[i]])
            if over > 1e-3 or near[0] < RULES.clearance - 5e-3:
                bad.append((self.net[i], at, 'off limits %.3f mm2' % over, 'nearest %.2f %s' % near))
        print(f'{len(fl)} teardrops, {len(bad)} without room')
        for b in bad:
            print('  ', *b)

    def land(self):
        """A cutout or ring end whose last stretch is narrowed moves to the
        point of its pad from which a full-width run reaches the track."""
        n = 0
        for bi, b in enumerate(self.po.bands):
            for e in (0, 1):
                end = b['ends'][e]
                if end[0] != 'pad' or end[1].kind not in ('cutout', 'ring') \
                        or self.W[bi][-1 if e else 0] > b['cap'] - 1e-6:
                    continue
                P = pad_points(self.po, bi, e)
                if not len(P):
                    continue
                x = self.X[bi][::-1] if e else self.X[bi]
                s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(x, axis=0), axis=1))]
                reg = self.po.allowed(self.net[bi], b['cap'], RULES.clearance, 0.0)[0].buffer(1e-3)
                best = None
                for run in (2.0, 4.0, 6.0, 9.0, 12.0):
                    m = int(np.searchsorted(s, run))
                    if m >= len(x) - 2:
                        break
                    o, u = x[m], x[m + 1] - x[m]
                    v = o - P
                    ln = np.linalg.norm(v, axis=1)
                    turn = np.arccos(np.clip((v @ u) / np.maximum(ln * np.linalg.norm(u), 1e-9), -1, 1))
                    seg = shapely.linestrings(np.stack([P, np.broadcast_to(o, P.shape)], axis=1))
                    ok = shapely.length(shapely.difference(seg, reg)) < 1e-6
                    c = np.where(ok, ln - s[m] + 3.0 * turn, np.inf)
                    if np.isfinite(c.min()) and (best is None or c.min() < best[0]):
                        best = (c.min(), m, P[c.argmin()])
                if best is None:
                    continue
                _, m, q = best
                ln = shapely.linestrings(np.vstack([q, x[m:]]))
                k = np.nonzero((self.pin[bi][::-1] if e else self.pin[bi])[1:])[0][0] + 1 if \
                    (self.pin[bi][::-1] if e else self.pin[bi])[1:].any() else len(x) - 1
                if k <= m:
                    continue
                ln = shapely.linestrings(np.vstack([q, x[m:k + 1]]))
                y = np.vstack([shapely.get_coordinates(shapely.line_interpolate_point(
                    ln, np.linspace(0, ln.length, k + 1))), x[k + 1:]])
                self.X[bi] = y[::-1].copy() if e else y
                n += 1
        return n

    def necks(self):
        """Necks as (band, first, last segment), grouped with the necks beside them."""
        runs = []
        for i, w in enumerate(self.W):
            on = np.r_[False, w < self.po.bands[i]['cap'] - 1e-6, False]
            runs += [(i, a, z) for a, z in zip(np.nonzero(~on[:-1] & on[1:])[0], np.nonzero(on[:-1] & ~on[1:])[0])]
        geo = [shapely.linestrings(self.X[i][a:z + 1]) for i, a, z in runs]
        wid = [float(self.W[i][a]) for i, a, z in runs]
        root = list(range(len(runs)))

        def top(q):
            while root[q] != q:
                q = root[q]
            return q
        for p in range(len(runs)):
            for q in range(p):
                if self.net[runs[p][0]] != self.net[runs[q][0]] and \
                        geo[p].distance(geo[q]) < (wid[p] + wid[q]) / 2 + RULES.neck_group_gap + \
                        RULES.extra(self.net[runs[p][0]], self.net[runs[q][0]]):
                    root[top(p)] = top(q)
        out = {}
        for q, r in enumerate(runs):
            out.setdefault(top(q), []).append(r)
        return list(out.values())

    def broken(self):
        """Segments too close to something, or bent too tightly, at their present widths."""
        band = np.concatenate([np.full(len(w), i) for i, w in enumerate(self.W)])
        w = np.concatenate(self.W)
        net = np.array(self.net)[band]
        P, Q = np.vstack([x[:-1] for x in self.X]), np.vstack([x[1:] for x in self.X])
        geo = shapely.linestrings(np.stack([P, Q], axis=1))
        bad = np.concatenate([self.bends(i) for i in range(len(self.X))]) < 0.95 * w
        for n, c in set(zip(net, w)):
            m = (net == n) & (w == c)
            reg = self.po.allowed(n, c, RULES.clearance, 0.0)[0].buffer(1e-3)
            shapely.prepare(reg)
            bad[m] |= ~shapely.contains(reg, geo[m])
        ia, ib = STRtree(geo).query(geo, predicate='dwithin', distance=max(RULES.widths) + RULES.clearance +
                                    RULES.extra_max)
        ok = net[ia] != net[ib]
        ia, ib = ia[ok], ib[ok]
        bad[ia[shapely.distance(geo[ia], geo[ib]) < (w[ia] + w[ib]) / 2 + RULES.clearance +
               extras(net[ia], net[ib]) - 1e-3]] = True
        seg = np.concatenate([np.arange(len(w)) for w in self.W])
        return geo[bad], band[bad], seg[bad]

    def grow(self, stretch=0.0, trust=0.15):
        """Necks open up together, one step at a time, for as long as the
        tracks around them can make room."""
        live = self.necks()
        old = self.broken()[0]
        first = {(i, a, z): (a, z) for g in live for i, a, z in g}
        base = {r: r for r in first}
        pts = shapely.points(np.vstack(self.X))
        while live:
            near = shapely.union_all([shapely.linestrings(self.X[i][a:z + 1]) for g in live for i, a, z in g])
            self.hold = shapely.distance(pts, near) > 25.0
            for g in live:
                for i, a, z in g:
                    self.W[i][a:z] = np.minimum(np.round(self.W[i][a:z] + WIDER, 1), self.po.bands[i]['cap'])
            for _ in range(2):
                self.solve(trust); self.respace(); self.follow()
            for _ in range(3 if stretch else 0):    # full-width runs in the way join the neck beside them
                more = False
                for s, bi, k in zip(*self.broken()):
                    for g in live:
                        for q, (i, a, z) in enumerate(g):
                            a0, z0 = first[base[(i, a, z)]]
                            edge = 1 if any(x[0] == 'pad' for x in self.po.bands[i]['ends']) else 0
                            if (i == bi and not a <= k < z and edge <= k < len(self.W[i]) - edge
                                    and a0 - stretch / STEP <= k < z0 + stretch / STEP):
                                new = (i, min(a, int(k)), max(z, int(k) + 1))
                                base[new] = base[(i, a, z)]
                                self.W[i][new[1]:new[2]] = self.W[i][a]
                                g[q], more = new, True
                if not more:
                    break
                for _ in range(2):
                    self.solve(trust); self.respace(); self.follow()
            stop = set()
            for s in self.broken()[0]:
                if len(old) and shapely.distance(old, s).min() < 0.5:
                    continue
                d = [min(shapely.linestrings(self.X[i][a:z + 1]).distance(s) for i, a, z in g) for g in live]
                for r in BLAME:
                    hit = {q for q, x in enumerate(d) if x < r}
                    if hit:
                        stop |= hit
                        break
            for q in stop:
                for i, a, z in live[q]:
                    self.W[i][a:z] = np.round(self.W[i][a:z] - WIDER, 1)
            print('   necks: %d opened, %d at their limit' % (len(live) - len(stop), len(stop)), flush=True)
            live = [g for q, g in enumerate(live) if q not in stop and
                    any(self.W[i][a] < self.po.bands[i]['cap'] - 1e-6 for i, a, z in g)]
            if stop:
                for _ in range(2):
                    self.solve(trust); self.respace(); self.follow()
        self.hold = None

    def energy(self):
        k = [np.maximum(np.abs(curvature(x)) - self.knots[0], 0) for x in self.X]
        return sum(float((x ** 2).sum()) * STEP for x in k)

    def respace(self):
        """Even node spacing again between pinned nodes."""
        for i, x in enumerate(self.X):
            p = np.unique(np.r_[0, np.nonzero(self.pin[i])[0], len(x) - 1])
            for a, b in zip(p, p[1:]):
                if b - a > 1:
                    ln = shapely.linestrings(x[a:b + 1])
                    x[a:b + 1] = shapely.get_coordinates(
                        shapely.line_interpolate_point(ln, np.linspace(0, ln.length, b - a + 1)))

    def export(self):
        for b, x, w in zip(self.po.bands, self.X, self.W):
            b['els'] = [['L', p, q] for p, q in zip(x[:-1], x[1:])]
            b['ew'] = [float(v) for v in w]
            b['ek'] = [RULES.clearance] * len(w)


def smooth(B, T, L, rounds=16, stretch=None):
    """Layout L of place() with its bends opened towards the bend radius.

    stretch: how much a neck may lengthen at each end to get wider; four track
    widths unless given."""
    stretch = 4 * RULES.width if stretch is None else stretch
    t0 = time.time()
    po = Portals(B, T)
    for b, l in zip(po.bands, L['bands']):
        assert b['net'] == l['net']
        b['els'] = [[e[0]] + [np.array(v) if isinstance(v, list) else v for v in e[1:]] for e in l['els']]
        b['ew'], b['ek'] = list(l['w']), list(l['k'])
    for bi, b in enumerate(po.bands):       # layouts placed at another width
        for e in (0, 1):
            if b['ends'][e][0] == 'pad' and b['ends'][e][1].kind in ('cutout', 'ring'):
                el, k = b['els'][-1 if e else 0], 2 if e else 1
                P = pad_points(po, bi, e)
                if el[0] == 'L' and len(P):
                    el[k] = P[np.argmin(np.linalg.norm(P - el[k], axis=1))]
    print('forks: %d forced vertices dropped' % refork(po))
    F = Flow(po)
    print(f'{F.off[-1]} nodes, {time.time() - t0:.0f} s', flush=True)
    trust = TRUST
    for r in range(rounds):
        F.run = FORK_RUN if r < rounds // 2 else 1.0
        D, sl = F.solve(trust)
        F.respace()
        F.follow()
        print(f'{r}: bending {F.energy():.2f}, slack {sl:.2f}, move {np.abs(D).max():.3f}, '
              f'{time.time() - t0:.0f} s', flush=True)
        trust = max(0.03, trust * 0.85)
        if r in (rounds // 2, rounds * 3 // 4, rounds - 1):
            print('   widths: %d narrowed, %d widened' % F.refit(r < rounds - 1), flush=True)
        if r in (rounds // 2, rounds * 3 // 4):
            print('   ends: %d moved' % F.land(), flush=True)
    for widen in (True, False):
        if widen:
            for _ in range(2):
                F.solve(0.05); F.respace(); F.follow()
            F.refit(False)
            F.grow(stretch)
            F.refit(True)
        for _ in range(3):
            D, sl = F.solve(0.05)
            F.respace()
            F.follow()
        print(f'settled: slack {sl:.2f}, {time.time() - t0:.0f} s; widths: %d narrowed, %d widened'
              % F.refit(widen), flush=True)
    F.step_back()
    F.seat_flares()
    F.flare_check()
    F.export()
    viol = po.sleeves.check()
    for i, (x, w, net) in enumerate(zip(F.X, F.W, F.net)):
        r = F.bends(i)
        for j in np.nonzero(r < 0.95 * w)[0]:
            viol.append(('bend radius', net, None, round(float(r[j]), 2), x[j].round(1).tolist()))
    print(len(viol), 'violations', dict(Counter(v[0] for v in viol)))
    for v in viol[:20]:
        print('  ', v[:5])
    return {'violations': [list(map(str, v)) for v in viol],
            'bands': [{'net': b['net'], 'els': [el_json(e) for e in b['els']], 'w': b['ew'], 'k': b['ek']}
                      for b in po.bands]}
