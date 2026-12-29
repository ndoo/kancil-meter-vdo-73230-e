"""Turn the node chains of the relaxed layout into tangent lines and arcs.

Each stretch of one width is covered by as few biarcs as keep every node
within TOL; an arc flatter than FLAT becomes a line.
"""
import math
from collections import Counter

import numpy as np

from .portals import Portals

TOL = 0.004
LOOSE = (0.01, 0.02, 0.03, 0.05)    # tried in turn where TOL would leave too tight a bend
FLARE = 7             # nodes a teardrop covers on a neck, kept as at most two pieces
SHIFT = 0.15          # largest move of a track where a bend that is too tight is refitted
CORNER = math.radians(1)    # largest corner a refitted bend may have at its joints
RUN = 1.9             # shortest neck piece left beside a width change by a refit
FLAT = 0.002          # sagitta below which an arc is a line


def tangents(X):
    d = np.diff(X, axis=0)
    L = np.linalg.norm(d, axis=1)
    u = d / L[:, None]
    t = np.vstack([u[0], u[:-1] * L[1:, None] + u[1:] * L[:-1, None], u[-1]])
    if len(X) > 2:      # end tangents continue the first and last bend
        t[0] = 2 * (u[0] @ t[1]) * u[0] - t[1]
        t[-1] = 2 * (u[-1] @ t[-2]) * u[-1] - t[-2]
    return t / np.linalg.norm(t, axis=1)[:, None]


def arc_from(p, t, q):
    """Arc from p with tangent t to q."""
    v = q - p
    n = np.array([-t[1], t[0]])
    h = v @ n
    L = float(np.linalg.norm(v))
    if L < 1e-9:
        return None
    turn = 2 * math.atan2(h, v @ t)
    if L * abs(math.tan(turn / 4)) / 2 < FLAT:
        return ['L', p, q]
    r = (v @ v) / (2 * h)
    c = p + r * n
    return ['A', c, abs(r), math.atan2(*(p - c)[::-1]), turn, None]


def biarc(p0, t0, p1, t1):
    v, t = p1 - p0, t0 + t1
    den = 2 * (1 - t0 @ t1)
    vt = v @ t
    d = (-vt + math.sqrt(vt * vt + den * (v @ v))) / den if den > 1e-9 else \
        (v @ v) / (4 * (v @ t1)) if abs(v @ t1) > 1e-9 else np.linalg.norm(v) / 4
    q = (p0 + p1 + d * (t0 - t1)) / 2
    a, b = arc_from(p0, t0, q), arc_from(p1, -t1, q)
    if b and b[0] == 'A':
        b = ['A', b[1], b[2], b[3] + b[4], -b[4], None]
    elif b:
        b = ['L', q, p1]
    return [e for e in (a, b) if e]


def dist(e, P):
    if e[0] == 'L':
        d = e[2] - e[1]
        s = np.clip((P - e[1]) @ d / (d @ d), 0, 1)
        return np.linalg.norm(P - e[1] - s[:, None] * d, axis=1)
    v = P - e[1]
    a = np.arctan2(v[:, 1], v[:, 0])
    rel = ((a - e[3]) * np.sign(e[4])) % (2 * math.pi)
    ends = [e[1] + e[2] * np.array([math.cos(x), math.sin(x)]) for x in (e[3], e[3] + e[4])]
    out = np.min([np.linalg.norm(P - q, axis=1) for q in ends], axis=0)
    return np.where(rel <= abs(e[4]), abs(np.linalg.norm(v, axis=1) - e[2]), out)


def convert(X, W, pad=(False, False)):
    T = tangents(X)
    d = np.diff(X, axis=0) / np.linalg.norm(np.diff(X, axis=0), axis=1)[:, None]
    if pad[0]:
        T[:2] = d[0]
    if pad[1]:
        T[-2:] = d[-1]
    cuts = sorted({0, len(W)} | {i for i in range(1, len(W)) if W[i] != W[i - 1]} |
                  ({1} if pad[0] else set()) | ({len(W) - 1} if pad[1] else set()))
    els, ew = [], []

    def cover(i, j, tol, strict=True):
        es = biarc(X[i], T[i], X[j], T[j])
        M = np.vstack([X[i:j + 1], (X[i:j] + X[i + 1:j + 1]) / 2])
        ok = es and np.min([dist(e, M) for e in es], axis=0).max() <= tol
        return (es
                if ok and all(e[0] == 'L' or abs(e[4]) < math.pi and (not strict or e[2] >= W[i]) for e in es)
                else None)

    for a, z in zip(cuts, cuts[1:]):
        i, tail = a, []
        if a and W[a] < W[a - 1] and z - a >= FLARE:
            head = next((h for tol in (TOL, *LOOSE) if (h := cover(a, a + FLARE, tol))), None)
            if head:
                els += head; ew += [float(W[a])] * len(head); i = a + FLARE
        if z < len(W) and W[z - 1] < W[z] and z - i >= FLARE:
            tail = next((h for tol in (TOL, *LOOSE) if (h := cover(z - FLARE, z, tol))), None) or []
            z -= FLARE if tail else 0
        while i < z:
            def fit(j):
                return cover(i, j, TOL)
            best, j, step = None, i, 1
            while j + step <= z:
                es = fit(j + step)
                if es:
                    best, j, step = es, j + step, step * 2
                elif step == 1:
                    break
                else:
                    step = max(1, step // 4)
            if best is None:
                best, j = next(((h, i + n) for tol in (TOL, *LOOSE) for n in (10, 8, 6, 5, 4, 3, 2)
                                if i + n <= z and (h := cover(i, i + n, tol))), (None, i + 1))
            if best is None:
                best = cover(i, j, LOOSE[-1], False) or [['L', X[i], X[j]]]
            els += best
            ew += [float(W[a])] * len(best)
            i = j
        els += tail; ew += [float(W[a])] * len(tail)
    return els, ew


def length(e):
    return float(np.linalg.norm(e[2] - e[1])) if e[0] == 'L' else abs(e[2] * e[4])


def end(e, last):
    if e[0] == 'L':
        return e[1 + last]
    a = e[3] + (e[4] if last else 0)
    return e[1] + e[2] * np.array([math.cos(a), math.sin(a)])


def refit(els, ew, pad=(False, False)):
    """Replace each bend tighter than its width by the nearest longer biarc."""
    done = []
    while True:
        bad = next((i for i, (e, w) in enumerate(zip(els, ew)) if e[0] == 'A' and
                    e[2] < w - 1e-6 and i not in done), None)
        if bad is None:
            return els, ew
        w, a, z = ew[bad], bad, bad + 1
        while a and ew[a - 1] == w:
            a -= 1
        while z < len(els) and ew[z] == w:
            z += 1
        neck = (a > 0 and ew[a - 1] > w, z < len(els) and ew[z] > w)
        lo, hi = a + (a == 0 and pad[0]), z - (z == len(els) and pad[1])
        best = None
        for i in range(lo, bad + 1):
            if neck[0] and i > a and sum(map(length, els[a:i])) < RUN:
                continue
            for j in range(bad + 1, hi + 1):
                if neck[1] and j < z and sum(map(length, els[j:z])) < RUN:
                    continue
                if sum(map(length, els[i:j])) > 12:
                    break
                t = [np.array([math.cos(q), math.sin(q)]) for q in (direction(els[i], 0), direction(els[j - 1], 1))]
                es = biarc(end(els[i], 0), t[0], end(els[j - 1], 1), t[1])
                if not es or any(e[0] == 'A' and (e[2] < w or abs(e[4]) >= math.pi) for e in es):
                    continue
                q = [direction(els[i], 0), *(direction(e, k) for e in es for k in (0, 1)), direction(els[j - 1], 1)]
                if any(abs(math.remainder(x - y, 2 * math.pi)) > CORNER for x, y in zip(q[::2], q[1::2])):
                    continue
                if (neck[0] and i == a or neck[1] and j == z) and sum(map(length, es)) < RUN:
                    continue
                M = np.array([end(['A', *e[1:4], e[4] * f, None], 1) if e[0] == 'A' else e[1] + f * (e[2] - e[1])
                              for e in els[i:j] for f in (0.25, 0.5, 0.75, 1)])
                d = np.min([dist(e, M) for e in es], axis=0).max()
                if d <= SHIFT and (best is None or d < best[0]):
                    best = (d, i, j, es)
        if best is None:
            done.append(bad)
            continue
        d, i, j, es = best
        print(f'refitted a bend at {np.round(end(els[bad], 0), 1).tolist()}: moved {d:.3f}, radii',
              [round(float(e[2]), 2) if e[0] == 'A' else 'line' for e in es])
        els, ew, done = els[:i] + es + els[j:], ew[:i] + [w] * len(es) + ew[j:], []


def direction(e, end):
    if e[0] == 'L':
        d = e[2] - e[1]
        return math.atan2(d[1], d[0])
    return e[3] + (e[4] if end else 0) + math.copysign(math.pi / 2, e[4])


def fit(B, T, L):
    """Layout L of smooth() as tangent lines and arcs."""
    po = Portals(B, T)
    kink = []
    for b, l in zip(po.bands, L['bands']):
        assert b['net'] == l['net']
        X = np.array([l['els'][0][1]] + [e[2] for e in l['els']], float)
        pad = [e[0] == 'pad' for e in b['ends']]
        b['els'], b['ew'] = refit(*convert(X, l['w'], pad), pad)
        b['ek'] = [l['k'][0]] * len(b['els'])
        for e, f in zip(b['els'], b['els'][1:]):
            k = abs((direction(f, 0) - direction(e, 1) + math.pi) % (2 * math.pi) - math.pi)
            kink.append((math.degrees(k), b['net'], np.round(f[1] if f[0] == 'L' else e[1], 1).tolist()))
    viol = po.sleeves.check()
    kinds = Counter(e[0] for b in po.bands for e in b['els'])
    print(sum(len(l['els']) for l in L['bands']), 'segments ->', dict(kinds))
    print('largest corners (deg):', [(round(k, 1), n, p) for k, n, p in sorted(kink, reverse=True)[:6]])
    print(len(viol), 'violations', dict(Counter(v[0] for v in viol)))
    for v in viol[:12]:
        print('  ', v[:5])
    js = lambda e: (['L', e[1].tolist(), e[2].tolist()] if e[0] == 'L'
                    else ['A', e[1].tolist(), float(e[2]), float(e[3]), float(e[4])])
    return {'violations': [list(map(str, v)) for v in viol],
            'bands': [{'net': b['net'], 'els': [js(e) for e in b['els']], 'w': b['ew'], 'k': b['ek']}
                      for b in po.bands]}
