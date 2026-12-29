"""Board geometry helpers: sample Edge.Cuts primitives as polylines."""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import sexp  # noqa: E402


def _xy(n):
    return float(n[1]), float(n[2])


def arc_points(s, m, e, step=0.25):
    """Points along a three-point arc."""
    (x1, y1), (x2, y2), (x3, y3) = s, m, e
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return np.array([s, e])
    ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1)
          + (x3**2 + y3**2) * (y1 - y2)) / d
    uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3)
          + (x3**2 + y3**2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1 = math.atan2(y1 - uy, x1 - ux)
    a2 = math.atan2(y2 - uy, x2 - ux)
    a3 = math.atan2(y3 - uy, x3 - ux)

    def norm(a):
        return a % (2 * math.pi)
    ccw = norm(a2 - a1) < norm(a3 - a1)
    span = norm(a3 - a1) if ccw else -norm(a1 - a3)
    n = max(2, int(abs(span) * r / step) + 1)
    t = np.linspace(0, 1, n)
    a = a1 + span * t
    return np.c_[ux + r * np.cos(a), uy + r * np.sin(a)]


def _xform(pts, at):
    if at is None:
        return pts
    x, y = float(at[1]), float(at[2])
    rot = float(at[3]) if len(at) > 3 else 0.0
    c = math.cos(math.radians(-rot))
    s = math.sin(math.radians(-rot))
    R = np.array([[c, -s], [s, c]])
    return pts @ R.T + [x, y]


def primitive_paths(node, layer, at=None, step=0.25, tag=None):
    """Yield (tag, Nx2 points) for line/arc/circle/rect/poly on `layer`."""
    k = node[0]
    lay = sexp.get1(node, 'layer')
    if not lay or lay[1] != layer:
        return
    uid = sexp.get1(node, 'uuid')
    tag = tag or (uid[1] if uid else k)
    if k in ('gr_line', 'fp_line'):
        p = np.array([_xy(sexp.get1(node, 'start')), _xy(sexp.get1(node, 'end'))])
        n = max(2, int(np.linalg.norm(p[1] - p[0]) / step) + 1)
        t = np.linspace(0, 1, n)[:, None]
        yield tag, _xform(p[0] + t * (p[1] - p[0]), at)
    elif k in ('gr_arc', 'fp_arc'):
        yield tag, _xform(arc_points(_xy(sexp.get1(node, 'start')),
                                     _xy(sexp.get1(node, 'mid')),
                                     _xy(sexp.get1(node, 'end')), step), at)
    elif k in ('gr_circle', 'fp_circle'):
        c = np.array(_xy(sexp.get1(node, 'center')))
        e = np.array(_xy(sexp.get1(node, 'end')))
        r = np.linalg.norm(e - c)
        n = max(16, int(2 * math.pi * r / step))
        a = np.linspace(0, 2 * math.pi, n + 1)
        yield tag, _xform(np.c_[c[0] + r * np.cos(a), c[1] + r * np.sin(a)], at)
    elif k in ('gr_rect', 'fp_rect'):
        (x0, y0), (x1, y1) = _xy(sexp.get1(node, 'start')), _xy(sexp.get1(node, 'end'))
        yield tag, _xform(np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1],
                                    [x0, y0]]), at)
    elif k in ('gr_poly', 'fp_poly'):
        pts = []
        for p in sexp.get1(node, 'pts')[1:]:
            if p[0] == 'xy':
                pts.append(_xy(p))
            elif p[0] == 'arc':
                pts.extend(arc_points(_xy(sexp.get1(p, 'start')),
                                      _xy(sexp.get1(p, 'mid')),
                                      _xy(sexp.get1(p, 'end')), step).tolist())
        pts.append(pts[0])
        yield tag, _xform(np.array(pts), at)


def board_paths(doc, layer, step=0.25):
    """All primitives on `layer`, including those inside footprints."""
    out = []
    for it in doc.items:
        n = it.node if it.key in ('gr_line', 'gr_arc', 'gr_circle', 'gr_rect',
                                  'gr_poly', 'footprint') else None
        if n is None:
            continue
        if it.key == 'footprint':
            at = sexp.get1(n, 'at')
            ref = n[1]
            for c in n:
                if isinstance(c, list) and c and c[0].startswith('fp_'):
                    for tag, p in primitive_paths(c, layer, at, step,
                                                  tag=f'{ref}@{at[1]},{at[2]}'):
                        out.append((tag, p))
        else:
            out.extend(primitive_paths(n, layer, None, step))
    return out
