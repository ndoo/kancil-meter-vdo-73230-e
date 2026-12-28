"""Teardrops that follow the narrow track at every width change."""
import math

from shapely.geometry import Point, Polygon

from .config import RULES


def points(e):
    """Start, middle (None for a line) and end of an element."""
    if e[0] == 'L':
        return e[1], None, e[2]
    c, r, a, s = e[1:5]
    p = lambda t: [c[0] + r * math.cos(t), c[1] + r * math.sin(t)]
    return p(a), p(a + s / 2), p(a + s)


def walk(els, back):
    """Points about every 0.1 along the elements, up to the teardrop's length."""
    out, s = [], 0.0
    for e in (reversed(els) if back else els):
        if e[0] == 'L':
            n = max(1, int(math.dist(e[1], e[2]) / 0.1))
            q = [[e[1][k] + (e[2][k] - e[1][k]) * i / n for k in (0, 1)] for i in range(n + 1)]
        else:
            n = max(1, int(e[2] * abs(e[4]) / 0.1))
            q = [[e[1][0] + e[2] * math.cos(e[3] + e[4] * i / n), e[1][1] + e[2] * math.sin(e[3] + e[4] * i / n)]
                 for i in range(n + 1)]
        for p in (reversed(q) if back else q):
            if out:
                s += math.dist(out[-1][0], p)
            if s > RULES.teardrop_length:
                return out
            if not out or math.dist(out[-1][0], p) > 1e-6:
                out.append((p, s))
    return out


def flare(els, back, lo, hi):
    w = walk(els, back)
    left, right = [], []
    for i, (p, s) in enumerate(w):
        a, b = w[max(i - 1, 0)][0], w[min(i + 1, len(w) - 1)][0]
        d = math.dist(a, b)
        n = (-(b[1] - a[1]) / d, (b[0] - a[0]) / d)
        h = (hi - (hi - lo) * s / RULES.teardrop_length) / 2
        left.append((p[0] + n[0] * h, p[1] + n[1] * h))
        right.append((p[0] - n[0] * h, p[1] - n[1] * h))
    return left + right[::-1]


def teardrops(board, layout):
    """[(net, polygon)] and the width changes that lie on a pad and need none."""
    pads = [(p['net'], Polygon(q)) for p in board['pads'] for q in p.get('poly', [])]
    made, on_pad = [], []
    for b in layout['bands']:
        els, ws = b['els'], b['w']
        for i in range(1, len(els)):
            if abs(ws[i] - ws[i - 1]) < 1e-6:
                continue
            p = points(els[i])[0]
            if any(n == b['net'] and g.distance(Point(p)) < 1e-6 for n, g in pads):
                on_pad.append((b['net'], p))
                continue
            back = ws[i - 1] < ws[i]
            made.append((b['net'], flare(els[:i] if back else els[i:], back,
                                         min(ws[i - 1:i + 1]), max(ws[i - 1:i + 1]))))
    return made, on_pad
