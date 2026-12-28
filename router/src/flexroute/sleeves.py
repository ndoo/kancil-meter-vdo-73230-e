"""Obstacle sites, their triangulation, and the sleeve of each track.

Every obstacle is a site: a centre and a radius (pads, holes, cutouts, edge
connector contacts, called fingers here, convex outline arcs, and points along
the outline).
The sites are triangulated, and each track of a topology becomes a sleeve, the
sequence of triangle edges it crosses, in order beside the other tracks on each
edge. The rule check on finished tracks is here too.
"""
import math
import multiprocessing
import os
from collections import defaultdict

import numpy as np
from scipy.spatial import Delaunay
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .config import RULES
from .graph import chains

ARC_SAMPLED = 3.0  # outline arcs from this radius up get samples on the arc too
SAMPLE = 0.8       # outline sample spacing
SHADOW_KINDS = ('arc', 'hole', 'ring', 'cutout')
TAU = 2 * math.pi
PART_PLAY = 0.03   # room for rounding where the pads of a part set the clearance


def unit(v):
    n = math.hypot(v[0], v[1])
    return np.array([v[0] / n, v[1] / n]) if n > 1e-12 else np.array([1.0, 0.0])


def cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


# ---------------------------------------------------------------- sites

class Site:
    def __init__(self, c, rho, kind, ref=None, net=None, rho_own=None, num=None):
        self.c = np.asarray(c, float)
        self.rho = rho
        self.kind = kind
        self.ref = ref
        self.net = net
        self.num = num
        self.rho_own = rho if rho_own is None else rho_own
        self.span = {}       # cutout pad num -> (a0, a1) angular span
        self.axis = None     # finger: unit vector from tip to root
        self.corner = False  # outline vertex that points into the board
        self.root = None     # finger: root edge midpoint
        self.rdir = None     # cutout: keep-out radius per 0.5 deg, from its real copper and opening
        self.rdir_own = {}   # cutout: the same for a track of one contact's net
        self.fan = None      # cutout: sorted angles of its mesh edges

    def covers(self, p):
        """Is p part of this cutout, contacts and opening?"""
        return np.linalg.norm(p - self.c) < self.rho + RULES.clearance

    def rho_to(self, p, net=None, sector=True):
        """Keep-out radius toward point p; for a track of net, its own cutout
        contact does not count."""
        rd = self.rdir_own.get(net, self.rdir) if self.rdir is not None else None
        if rd is None:
            return self.rho
        a = math.degrees(math.atan2(p[1] - self.c[1], p[0] - self.c[0])) % 360
        n = len(rd)
        lo, hi = a - 1.0, a + 1.0
        if sector and self.fan is not None and len(self.fan) > 1:
            # the track bends about this site across the sector its edge covers
            f = self.fan
            k = int(np.searchsorted(f, a)) % len(f)
            nxt, prv = f[k], f[k - 1]
            if abs((nxt - a + 180) % 360 - 180) < abs((prv - a + 180) % 360 - 180):
                k_ = k
            else:
                k_ = k - 1
            here = f[k_ % len(f)]
            before, after = f[(k_ - 1) % len(f)], f[(k_ + 1) % len(f)]
            lo = here - ((here - before) % 360) / 2
            hi = here + ((after - here) % 360) / 2
        b0, b1 = int(math.floor(lo * 2)), int(math.ceil(hi * 2))
        return float(max(rd[q % n] for q in range(b0, b1 + 1)))


def build_sites(B):
    fps = {f['ref']: f for f in B['footprints']}
    ext, *holes = B['outline'][0]
    free = Polygon(ext, holes)
    sites, by_pad = [], {}

    npth = [p for p in B['pads'] if p['npth']]
    copper = [p for p in B['pads'] if not p['npth'] and p.get('poly')]
    ringed = set()
    for p in copper:
        if p['role']:
            continue
        poly = np.array(p['poly'][0])
        hole = None
        for h in npth:
            if Polygon(poly).convex_hull.contains(Point(h['pos'])):
                hole = h
        if hole is not None:
            c = np.array(hole['pos'])
            ringed.add(id(hole))
        else:
            c = np.array(p['pos'])
        rho = float(np.max(np.linalg.norm(poly - c, axis=1)))
        s = Site(c, rho, 'ring', p['ref'], p['net'], rho_own=0.0, num=p['num'])
        sites.append(s)
        by_pad[(p['ref'], p['num'])] = s
    for h in npth:
        if id(h) not in ringed:
            sites.append(Site(h['pos'], h['drill'] / 2 + RULES.relief_clearance, 'hole', h['ref']))
    cutout_sites = {}
    for ref, f in fps.items():
        if f['role'] != 'cutout':
            continue
        c = np.array(f['pos'])
        pads = [p for p in copper if p['ref'] == ref]
        rho = max(float(np.max(np.linalg.norm(np.array(p['poly'][0]) - c, axis=1)))
                  for p in pads)
        opening = Polygon(min(free.interiors, key=lambda r: Polygon(r).centroid.distance(Point(c))))
        r_open = min((e['r'] for e in B['edges'] if e['ref'] == ref and e['type'] == 'arc'
                      and np.linalg.norm(np.array(e['c']) - c) < 0.01),
                     default=opening.exterior.distance(Point(c)))
        s = Site(c, rho, 'cutout', ref, {p['net'] for p in pads}, rho_own=r_open)
        reach = 2 * max(rho, opening.hausdorff_distance(Point(c)))

        def raycast(body):
            rd = []
            for k in range(720):
                u = np.array([math.cos(math.radians(k / 2)), math.sin(math.radians(k / 2))])
                hit = LineString([c, c + reach * u]).intersection(body)
                rd.append(max((float(np.linalg.norm(np.array(q) - c))
                               for g in getattr(hit, 'geoms', [hit]) for q in g.coords),
                              default=0.0))
            return np.array(rd)
        s.rdir = raycast(unary_union([Polygon(p['poly'][0]) for p in pads] + [opening]))
        for p in pads:
            s.rdir_own[p['net']] = raycast(unary_union(
                [Polygon(q['poly'][0]) for q in pads if q['net'] != p['net']] + [opening]))
        for p in pads:
            q = np.array(p['poly'][0]) - c
            ang = np.arctan2(q[:, 1], q[:, 0])
            mid = math.atan2(p['pos'][1] - c[1], p['pos'][0] - c[0])
            rel = (ang - mid + math.pi) % TAU - math.pi
            s.span[p['num']] = (mid + rel.min(), mid + rel.max(), p['net'])
            by_pad[(ref, p['num'])] = s
        sites.append(s)
        cutout_sites[ref] = s
    for p in copper:
        if p['role'] != 'edge_connector':
            continue
        poly = np.array(p['poly'][0])
        org = np.array(fps[p['ref']]['pos'])
        c = poly.mean(axis=0)
        ev, evec = np.linalg.eigh(np.cov((poly - c).T))
        long_ax = evec[:, int(np.argmax(ev))]
        half = max(p['size']) / 2
        if (c - org) @ long_ax < 0:
            long_ax = -long_ax
        root = c + half * long_ax
        s = Site(root - 0.5 * long_ax, min(p['size']) / 2, 'finger', p['ref'], p['net'],
                 rho_own=0.0, num=p['num'])
        s.axis, s.root = long_ax, root
        sites.append(s)
        by_pad[(p['ref'], p['num'])] = s
        # the rest of the finger is copper too: sites along its centreline
        w2 = min(p['size']) / 2
        d = 0.5 + SAMPLE
        while d <= max(p['size']) - w2 + 1e-6:
            sites.append(Site(root - d * long_ax, w2, 'pad', p['ref'], p['net'],
                              rho_own=0.0, num=p['num']))
            d += SAMPLE

    # convex outline arcs: the centre lies on the cut side of the arc
    arcs = []
    for e in B['edges']:
        if e['type'] != 'arc':
            continue
        c, m = np.array(e['c']), np.array(e['m'])
        if e['ref'] in cutout_sites and np.linalg.norm(c - cutout_sites[e['ref']].c) < 0.01:
            continue
        if any(s.covers(m) for s in cutout_sites.values()):
            continue
        probe = m + 0.05 * unit(c - m)
        if free.contains(Point(probe)):
            continue
        tip = RULES.relief_clearance if slit_ends([e], free) else 0.0
        s = Site(c, e['r'] + tip, 'arc', e['ref'])
        s.cut = e['r']
        sites.append(s)
        arcs.append(s)
    # outline samples, except where a convex arc site already covers them
    for ring in [ext] + holes:
        R = np.array(ring)
        for a, b in zip(R, np.roll(R, -1, axis=0)):
            n = max(1, int(math.ceil(np.linalg.norm(b - a) / SAMPLE)))
            for k in range(n):
                q = a + (b - a) * k / n
                if any(np.linalg.norm(q - s.c) <= s.cut + 0.05 for s in arcs if s.cut < ARC_SAMPLED):
                    continue
                if any(s.covers(q) for s in cutout_sites.values()):
                    continue
                st = Site(q, 0.0, 'edge')
                if k == 0:
                    fr = free.intersection(Point(q).buffer(0.3)).area / (math.pi * 0.09)
                    st.corner = fr < 0.45
                sites.append(st)
    # merge coincident centres
    out, seen = [], {}
    for s in sites:
        key = (round(s.c[0], 3), round(s.c[1], 3))
        if key in seen:
            t = seen[key]
            if s.rho > t.rho:
                out[out.index(t)] = s
                seen[key] = s
            continue
        seen[key] = s
        out.append(s)
    for i, s in enumerate(out):
        s.id = i
    return out, by_pad, free


def pad_extra(B, net, pad):
    """RULES.extra between a net's tracks and a pad. Beside a pad of its own on
    the same part a track gets no more room than the part leaves."""
    x = RULES.extra(net, pad['net'])
    own = [Polygon(q) for p in B['pads'] if x and p['net'] == net and p['ref'] == pad['ref'] for q in p.get('poly', [])]
    if own:
        apart = min(g.distance(Polygon(q)) for g in own for q in pad['poly'])
        x = min(x, max(0.0, apart - PART_PLAY - RULES.clearance))
    return x


# ------------------------------------------------------------- topology

def bands_from_topo(T, by_pad):
    """The topology graph as bands: pad to pad, or pad to a fork."""
    X = np.array(T['xy'])
    N = len(X)
    adj = defaultdict(list)
    for i, j in T['edges']:
        adj[i].append(j); adj[j].append(i)
    ch = chains(N, T['edges'], T['term'])
    ends = defaultdict(list)          # junction node -> [(chain idx, which end)]
    for k, c in enumerate(ch):
        for e, node in ((0, c[0]), (1, c[-1])):
            if not T['term'][node] and len(adj[node]) >= 3:
                ends[node].append((k, e))

    def outdir(k, e, L=4.0):
        c = ch[k] if e == 0 else ch[k][::-1]
        p0 = X[c[0]]
        for n in c[1:]:
            if np.linalg.norm(X[n] - p0) >= L:
                return unit(X[n] - p0)
        return unit(X[c[-1]] - p0)

    def edges_of(k, node):
        return {T['edge'][n] for n in ch[k] if n != node and T.get('edge') and T['edge'][n] >= 0}

    # pair the two most opposite chains at each junction as the trunk
    link = {}                          # (chain, end) -> (chain, end) through a junction
    for node, free_es in ends.items():
        while len(free_es) >= 2:
            best = None
            for a in range(len(free_es)):
                for b in range(a + 1, len(free_es)):
                    d = outdir(*free_es[a]) @ outdir(*free_es[b])
                    if edges_of(free_es[a][0], node) & edges_of(free_es[b][0], node):
                        d += 2.0       # a track crosses each mesh edge once
                    if best is None or d < best[0]:
                        best = (d, a, b)
            _, a, b = best
            ea, eb = free_es[a], free_es[b]
            link[ea] = eb; link[eb] = ea
            free_es = [x for i, x in enumerate(free_es) if i not in (a, b)]

    used, bands = set(), []
    for k in range(len(ch)):
        if k in used:
            continue
        # walk to one end of the trunk
        cur, e = k, 0
        while (cur, e) in link:
            nk, ne = link[(cur, e)]
            cur, e = nk, 1 - ne
            if cur == k:
                break
        seq = []
        while True:
            used.add(cur)
            c = ch[cur] if e == 0 else ch[cur][::-1]
            seq.extend(c if not seq else c[1:])
            far = (cur, 1 - e)
            if far in link:
                cur, e = link[far]
                if cur in used:
                    break
            else:
                break
        bands.append({'net': T['nets'][T['net'][seq[0]]], 'nodes': seq,
                      'pts': X[seq].copy(), 'ends': [None, None]})
    # resolve ends
    junction_owner = {}
    for b in bands:
        for e, node in ((0, b['nodes'][0]), (1, b['nodes'][-1])):
            t = T['term'][node]
            if t:
                ref, num = t.split('.')
                b['ends'][e] = ('pad', by_pad[(ref, num)], num)
            else:
                b['ends'][e] = ('fork', node)
        for node in b['nodes'][1:-1]:
            junction_owner.setdefault(node, b)
    for b in bands:
        for e in (0, 1):
            if b['ends'][e][0] == 'fork':
                node = b['ends'][e][1]
                parent = junction_owner.get(node)
                if parent is None or parent is b:
                    b['ends'][e] = ('free', X[node])
                else:
                    b['ends'][e] = ('fork', parent, X[node])
    return bands


# ----------------------------------------------------------- triangulation

CHECK_JOBS = os.cpu_count() or 1
_CTX = None


def _check_part(idx):
    """Clearances of the shapes in idx to everything (run in a worker)."""
    c = _CTX
    P, tree, out = c['P'], c['tree'], []
    for a_ in idx:
        bi, net, g, e, w, ka = P[a_]
        for k in tree.query(g.buffer(RULES.clearance + RULES.extra_max)):
            bj, net2, g2, _, _, kb = P[k]
            if k <= a_ or net2 == net:
                continue
            d = g.distance(g2)
            x = RULES.extra(net, net2)
            if d < min(ka, kb) + x - 1e-3:
                q = g.intersection(g2.buffer(RULES.clearance + x)).centroid
                out.append(('track to track', net, net2, round(d, 3),
                            [round(q.x, 1), round(q.y, 1)], bi, bj))
        for pn, pg, extra in c['pads']:
            x = extra.get(net, 0.0)
            if pn != net and g.distance(pg) < x + (
                    RULES.clearance if ka >= RULES.clearance else RULES.pad_clearance_reduced) - 1e-3:
                q = g.intersection(pg.buffer(RULES.clearance + x)).centroid
                out.append(('track to pad', net, pn, round(g.distance(pg), 3),
                            [round(q.x, 1), round(q.y, 1)]))
        d = g.distance(c['edge'])
        if d < RULES.clearance - 1e-3 or not c['free'].contains(g.centroid):
            x = g.intersection(c['edge'].buffer(RULES.clearance))
            q = x.centroid if not x.is_empty else g.centroid
            out.append(('track to edge', net, None, round(d, 3), [round(q.x, 1), round(q.y, 1)]))
        for tip in c['tips']:
            d = g.distance(tip)
            if RULES.clearance <= d < RULES.clearance + RULES.relief_clearance - 1e-3:
                q = tip.centroid
                out.append(('track to slit end or mounting hole', net, None,
                            round(d - RULES.relief_clearance, 3), [round(q.x, 1), round(q.y, 1)]))
        for h in c['holes']:
            if g.distance(h) < RULES.clearance - 1e-3:
                out.append(('track to hole', net, None, round(g.distance(h), 3),
                            [round(h.centroid.x, 1), round(h.centroid.y, 1)]))
    return out


def exact_outline(edges, step=0.02):
    """Edge.Cuts as dense polylines from the drawn lines and arcs."""
    out = []
    for e in edges:
        if e['type'] == 'line':
            out.append(LineString([e['a'], e['b']]))
            continue
        c = np.array(e['c'])
        if e['type'] == 'circle' or 'a' not in e:
            t = np.linspace(0, TAU, max(16, int(TAU * e['r'] / step)))
        else:
            ang = lambda q: math.atan2(q[1] - c[1], q[0] - c[0])
            a0, am, a1 = ang(e['a']), ang(e['m']), ang(e['b'])
            sw = (a1 - a0) % TAU
            if (am - a0) % TAU > sw:
                sw -= TAU
            t = a0 + np.linspace(0, sw, max(4, int(abs(sw) * e['r'] / step)))
        out.append(LineString(np.c_[c[0] + e['r'] * np.cos(t), c[1] + e['r'] * np.sin(t)]))
    return MultiLineString(out)


def plain_holes(B):
    """Plain holes, those without a ring of their own."""
    refs = {p['ref'] for p in B['pads'] if not p['npth']}
    return [Point(p['pos']).buffer(p['drill'] / 2, quad_segs=32)
            for p in B['pads'] if p['npth'] and p['ref'] not in refs]


def slit_ends(edges, free):
    """Inside arcs of the outline of radius up to relief_radius turning a quarter
    circle or more, where bending the flex concentrates stress."""
    out = []
    for e in edges:
        if e['type'] != 'arc' or e['r'] > RULES.relief_radius or free.contains(Point(e['c'])):
            continue
        g = exact_outline([e]).geoms[0]
        if g.length >= math.pi / 2 * e['r'] * 0.99:
            out.append(g)
    return out


class Mesh:
    def __init__(self, sites):
        P = np.array([s.c for s in sites])
        self.tri = Delaunay(P)
        E = set()
        for a, b, c in self.tri.simplices:
            for i, j in ((a, b), (b, c), (a, c)):
                E.add((min(i, j), max(i, j)))
        self.edges = sorted(E)
        self.P = P
        self.lines = [LineString([P[i], P[j]]) for i, j in self.edges]
        self.tree = STRtree(self.lines)
        self.incident = defaultdict(list)
        for k, (i, j) in enumerate(self.edges):
            self.incident[i].append(k); self.incident[j].append(k)
        for v, s in enumerate(sites):
            if s.rdir is not None:
                o = [P[j if i == v else i] - P[v] for i, j in (self.edges[k] for k in self.incident[v])]
                s.fan = np.sort(np.degrees(np.arctan2([d[1] for d in o], [d[0] for d in o])) % 360)

    def shadow_sites(self, sites):
        """Per edge, the obstacle sites other than its ends whose keep-out may
        reach across it."""
        self.shad = defaultdict(list)
        for s in sites:
            if s.kind not in SHADOW_KINDS:
                continue
            reach = max(s.rho, max(s.rdir) if s.rdir is not None else 0.0) + RULES.clearance + RULES.widths[0] / 2
            for k in self.tree.query(Point(s.c).buffer(reach)):
                rim = getattr(s, 'cut', 0.0) >= ARC_SAMPLED and any(
                    np.linalg.norm(self.P[v] - s.c) <= s.cut + 0.05 for v in self.edges[k])
                if s.id not in self.edges[k] and not rim:
                    self.shad[int(k)].append(s)

    def end_span(self, sites, k, keep, m):
        """Along edge k, the length from each end that a track centre must keep
        clear (keep-out radius keep(site, toward) plus m), counting every
        obstacle whose keep-out overlaps that end's, and the site that binds."""
        i, j = self.edges[k]
        A, B = sites[i].c, sites[j].c
        L = float(np.linalg.norm(B - A))
        u = (B - A) / L
        iv = []
        for s in self.shad.get(k, ()):
            d = s.c - A
            t0 = float(d @ u)
            near = A + min(L, max(0.0, t0)) * u
            R = keep(s, near) + m
            h = abs(float(u[0] * d[1] - u[1] * d[0]))
            if R <= 0 or h >= R:
                continue
            dt = math.sqrt(R * R - h * h)
            iv.append((t0 - dt, t0 + dt, s.id))
        out = []
        for base, end, fwd in ((i, B, True), (j, A, False)):
            cov, bind = keep(sites[base], end) + m, base
            ivs = sorted((a, b, q) if fwd else (L - b, L - a, q) for a, b, q in iv)
            changed = True
            while changed:
                changed = False
                for a, b, q in ivs:
                    if a <= cov + 1e-9 and b > cov + 1e-9:
                        cov, bind, changed = b, q, True
            out += [cov, bind]
        return tuple(out)

    def crossings(self, pts):
        """[(edge index, t along edge from its first site, s along path)]."""
        out, s0 = [], 0.0
        for p, q in zip(pts, pts[1:]):
            seg = LineString([p, q])
            L = float(np.linalg.norm(q - p))
            hits = []
            for k in self.tree.query(seg):
                i, j = self.edges[k]
                a, b = self.P[i], self.P[j]
                r, d = q - p, b - a
                den = cross(r, d)
                if abs(den) < 1e-12:
                    continue
                u = cross(a - p, d) / den
                t = cross(a - p, r) / den
                if -1e-9 <= u < 1 - 1e-9 and 0 < t < 1:
                    hits.append((u, k, t))
            for u, k, t in sorted(hits):
                out.append([k, t, s0 + u * L])
            s0 += L
        # cancel back-and-forth crossings of one edge
        st = []
        for x in out:
            if st and st[-1][0] == x[0]:
                st.pop()
            else:
                st.append(x)
        return st


def sample_els(els, step=0.2):
    pts = []
    for e in els:
        if e[0] == 'L':
            p, q = e[1], e[2]
            n = max(1, int(np.linalg.norm(q - p) / step))
            pts += [p + (q - p) * k / n for k in range(n + 1)]
        else:
            c, r, a0, sw = e[1:5]
            n = max(2, int(abs(sw) * r / step))
            pts += [c + r * np.array([math.cos(a0 + sw * k / n), math.sin(a0 + sw * k / n)])
                    for k in range(n + 1)]
    return np.array(pts)


def path_point(P, dist):
    """Point at arc length dist along polyline P (clamped)."""
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    acc = 0.0
    for k, L in enumerate(seg):
        if acc + L >= dist and L > 0:
            return P[k] + (P[k + 1] - P[k]) * (dist - acc) / L
        acc += L
    return P[-1]


class Sleeves:
    """The tracks of a topology as bands, with the mesh edges each one crosses."""

    def __init__(self, B, T):
        self.B = B
        self.sites, self.by_pad, self.free = build_sites(B)
        self.mesh = Mesh(self.sites)
        self.node_edge = T['edge']
        self.bands = bands_from_topo(T, self.by_pad)
        for b in self.bands:
            # a finger end comes first, so that its exit is the start of the band
            if self.finger(b, 1) and not self.finger(b, 0):
                b['pts'] = b['pts'][::-1].copy()
                b['ends'] = b['ends'][::-1]
                b['nodes'] = b['nodes'][::-1]
            b['cap'] = RULES.width
            b['p0'] = self.end_point(b, 0)
            b['p1'] = self.end_point(b, 1)
        self.on_edge = defaultdict(list)      # edge -> [(place along it, band)], in order
        for bi, b in enumerate(self.bands):
            L = float(np.sum(np.linalg.norm(np.diff(b['pts'], axis=0), axis=1)))
            b['x'] = [x for x in self.mesh.crossings(b['pts'])
                      if 1e-6 < x[2] < L - 1e-6]     # a fork node on an edge is not a crossing
            for k, t, _ in b['x']:
                self.on_edge[k].append((t, bi))
        for lst in self.on_edge.values():
            lst.sort()

    def finger(self, b, e):
        x = b['ends'][e]
        return x[0] == 'pad' and x[1].kind == 'finger'

    def end_point(self, b, e, toward=None):
        """Where band b's end e meets its pad or parent, facing toward."""
        kind = b['ends'][e]
        if kind[0] == 'fork':
            return np.asarray(kind[2], float)
        if kind[0] == 'free':
            return np.asarray(kind[1], float)
        s, num = kind[1], kind[2]
        if s.kind == 'finger':
            return s.root.copy()
        ref = toward if toward is not None else path_point(b['pts'] if e == 0 else b['pts'][::-1], 8.0)
        v = unit(ref - s.c)
        ang = math.atan2(v[1], v[0])
        if s.kind == 'cutout':
            a0, a1, _ = s.span[num]
            m = (b['cap'] / 2 + 0.3) / s.rho
            span = a1 - a0
            rel = (ang - a0) % TAU
            if rel > span:
                rel = span if rel - span < (TAU - span) / 2 else 0.0
            rel = min(max(rel, m), span - m)
            ang = a0 + rel
        return s.c + max(s.rho - 0.15, 0.0) * np.array([math.cos(ang), math.sin(ang)])

    # -- rule check on the drawn copper
    def shapes(self):
        polys = []
        for bi, b in enumerate(self.bands):
            for e, w, k in zip(b['els'], b['ew'], b['ek']):
                pts = sample_els([e], 0.1)
                g = LineString(pts).buffer(w / 2, cap_style=1, quad_segs=16) if len(pts) > 1 \
                    else Point(pts[0]).buffer(w / 2)
                polys.append((bi, b['net'], g, e, w, k))
        return polys

    def check(self):
        global _CTX
        P = self.shapes()
        _CTX = dict(P=P, tree=STRtree([p[2] for p in P]),
                    pads=[(p['net'], Polygon(pl), x) for p in self.B['pads'] if p.get('poly')
                          for x in [{n: pad_extra(self.B, n, p) for n in {q[1] for q in P}}] for pl in p['poly']],
                    holes=[Point(p['pos']).buffer(p['drill'] / 2) for p in self.B['pads'] if p['npth']],
                    edge=exact_outline(self.B['edges']), free=self.free,
                    tips=slit_ends(self.B['edges'], self.free) + plain_holes(self.B))
        n = len(P)
        chunks = [range(i, n, CHECK_JOBS) for i in range(CHECK_JOBS)]
        with multiprocessing.get_context('fork').Pool(CHECK_JOBS) as pool:
            parts = pool.map(_check_part, chunks)
        _CTX = None
        out = [v for part in parts for v in part]
        # arc radius no smaller than the track width
        for b in self.bands:
            for e, w in zip(b['els'], b['ew']):
                if e[0] == 'A' and e[2] < w - 1e-6 and abs(e[4]) > math.radians(3):
                    out.append(('bend radius', b['net'], str(e[5]), round(e[2], 2),
                                [round(float(e[1][0]), 1), round(float(e[1][1]), 1)]))
        # square finger exits
        for b in self.bands:
            if self.finger(b, 0):
                s = b['ends'][0][1]
                e = b['els'][0]
                d = unit(e[2] - e[1]) if e[0] == 'L' else \
                    np.array([-math.sin(e[3]), math.cos(e[3])]) * np.sign(e[4])
                if abs(cross(d, s.axis)) > math.radians(1.2) or d @ s.axis < 0:
                    out.append(('edge connector exit', b['net'], None,
                                round(math.degrees(math.asin(min(1, abs(cross(d, s.axis))))), 1),
                                s.root.round(1).tolist()))
        return out
