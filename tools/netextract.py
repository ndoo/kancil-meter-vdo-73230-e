"""Copper islands of a graphics-only board and the terminals each touches.

Usage: netextract.py BOARD.kicad_pcb [terminals.json]

Unions every F.Cu graphic (lines, arcs, polys, rects, circles) and footprint
pad into islands, then reports which named terminal points fall on each
island. Terminals come from a JSON list of {"name", "x", "y"}.
"""
import json
import math
import os
import sys

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(__file__))
import geom  # noqa: E402
import sexp  # noqa: E402


def _layers(n):
    lay = sexp.get1(n, 'layer')
    if lay:
        return [lay[1]]
    lays = sexp.get1(n, 'layers')
    return list(lays[1:]) if lays else []


def _width(n):
    st = sexp.get1(n, 'stroke')
    w = sexp.get1(st, 'width') if st else sexp.get1(n, 'width')
    return float(w[1]) if w else 0.0


def copper_shapes(doc, layer='F.Cu'):
    shapes = []
    for it in doc.items:
        if it.key not in ('gr_line', 'gr_arc', 'gr_poly', 'gr_rect',
                          'gr_circle', 'segment', 'arc'):
            continue
        n = it.node
        if layer not in _layers(n):
            continue
        k = it.key
        w = _width(n)
        fill = sexp.get1(n, 'fill')
        filled = fill is not None and fill[1] in ('yes', 'solid')
        if k in ('gr_line', 'segment'):
            s = sexp.get1(n, 'start')
            e = sexp.get1(n, 'end')
            shapes.append(LineString([(float(s[1]), float(s[2])),
                                      (float(e[1]), float(e[2]))])
                          .buffer(max(w, 0.01) / 2))
        elif k in ('gr_arc', 'arc'):
            p = geom.arc_points(*(tuple(map(float, sexp.get1(n, q)[1:3]))
                                  for q in ('start', 'mid', 'end')), step=0.1)
            shapes.append(LineString(p).buffer(max(w, 0.01) / 2))
        elif k == 'gr_poly':
            for _, p in geom.primitive_paths(n, layer, None, 0.1):
                g = Polygon(p).buffer(0)
                shapes.append(g.buffer(w / 2) if w else g)
        elif k == 'gr_rect':
            s = sexp.get1(n, 'start')
            e = sexp.get1(n, 'end')
            g = box(min(float(s[1]), float(e[1])), min(float(s[2]), float(e[2])),
                    max(float(s[1]), float(e[1])), max(float(s[2]), float(e[2])))
            shapes.append(g if filled else g.exterior.buffer(max(w, 0.01) / 2))
        elif k == 'gr_circle':
            c = sexp.get1(n, 'center')
            e = sexp.get1(n, 'end')
            cx, cy = float(c[1]), float(c[2])
            r = math.hypot(float(e[1]) - cx, float(e[2]) - cy)
            g = Point(cx, cy).buffer(r, 64)
            shapes.append(g if filled else g.exterior.buffer(max(w, 0.01) / 2))
    return shapes


def footprint_pads(doc, layer='F.Cu'):
    """Pad outlines as (ref_at, number, polygon)."""
    out = []
    for it in doc.find('footprint'):
        n = it.node
        at = sexp.get1(n, 'at')
        fx, fy = float(at[1]), float(at[2])
        frot = float(at[3]) if len(at) > 3 else 0.0
        for p in sexp.get(n, 'pad'):
            lays = sexp.get1(p, 'layers')
            if layer not in lays[1:] and '*.Cu' not in lays[1:]:
                continue
            pat = sexp.get1(p, 'at')
            px, py = float(pat[1]), float(pat[2])
            prot = float(pat[3]) if len(pat) > 3 else 0.0
            polys = []
            prims = sexp.get1(p, 'primitives')
            if prims:
                for g in prims[1:]:
                    if g[0] == 'gr_poly':
                        for _, q in geom.primitive_paths(
                                g + [['layer', layer]], layer, None, 0.1):
                            polys.append(Polygon(q).buffer(0))
            size = sexp.get1(p, 'size')
            sx, sy = float(size[1]), float(size[2])
            shp = p[3]
            if shp == 'circle':
                polys.append(Point(0, 0).buffer(sx / 2, 32))
            elif shp in ('rect', 'roundrect', 'oval', 'custom'):
                polys.append(box(-sx / 2, -sy / 2, sx / 2, sy / 2))
            g = unary_union(polys)
            # pad rotation in KiCad files is absolute (includes footprint rot)
            g = _rot(g, prot)
            ox, oy = _rotpt(px, py, frot)
            g = _shift(g, fx + ox, fy + oy)
            out.append((f'{fx},{fy}', p[1], g))
    return out


def _rotpt(x, y, deg):
    a = math.radians(-deg)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def _rot(g, deg):
    return affinity.rotate(g, -deg, origin=(0, 0))


def _shift(g, dx, dy):
    return affinity.translate(g, dx, dy)


def islands(doc):
    shapes = copper_shapes(doc)
    pads = footprint_pads(doc)
    u = unary_union(shapes + [g for _, _, g in pads])
    return list(getattr(u, 'geoms', [u])), pads


def main():
    doc = sexp.load(sys.argv[1])
    isl, pads = islands(doc)
    terms = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else []
    res = []
    for i, g in enumerate(isl):
        names = [t['name'] for t in terms if g.buffer(0.05).contains(Point(t['x'], t['y']))]
        res.append({'island': i, 'area': round(g.area, 1),
                    'bounds': [round(v, 1) for v in g.bounds], 'terminals': names})
    res.sort(key=lambda r: -r['area'])
    for r in res:
        print(r)


if __name__ == '__main__':
    main()
