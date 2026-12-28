"""Dump a board as JSON, in millimetres. Runs with KiCad's own Python.

Usage: kicad_read.py BOARD.kicad_pcb LAYER ERROR_MM OUT.json

Curves in pads are drawn as polygons that stay within ERROR_MM of them.
"""
import json
import math
import sys

import pcbnew

OWN = 'f1e7c0de-0000-5'      # as in write.py, which KiCad's Python cannot import


def mm(v):
    return [pcbnew.ToMM(v.x), pcbnew.ToMM(v.y)]


def chain(ol):
    return [mm(ol.CPoint(j)) for j in range(ol.PointCount())]


def rectangle(s):
    """Lines and corner arcs of a rectangle."""
    c = [mm(q) for q in s.GetRectCorners()]
    r = pcbnew.ToMM(s.GetCornerRadius()) if hasattr(s, 'GetCornerRadius') else 0
    out, ends = [], []
    for i, q in enumerate(c):
        to = []
        for o in (c[i - 1], c[(i + 1) % 4]):
            n = math.dist(q, o)
            to.append([(o[0] - q[0]) / n * r, (o[1] - q[1]) / n * r])
        a, b = ([q[0] + t[0], q[1] + t[1]] for t in to)
        ends.append((a, b))
        if r:
            k = 1 - math.sqrt(0.5)
            out.append({'type': 'arc', 'c': [q[0] + to[0][0] + to[1][0], q[1] + to[0][1] + to[1][1]], 'r': r,
                        'a': a, 'm': [q[0] + k * (to[0][0] + to[1][0]), q[1] + k * (to[0][1] + to[1][1])], 'b': b})
    return out + [{'type': 'line', 'a': ends[i][1], 'b': ends[(i + 1) % 4][0]} for i in range(4)
                  if math.dist(ends[i][1], ends[(i + 1) % 4][0]) > 1e-6]


def lines(pts):
    return [{'type': 'line', 'a': a, 'b': b} for a, b in zip(pts, pts[1:])]


def shapes(items, error, ref=None):
    out = []
    for s in items:
        if s.GetClass() not in ('PCB_SHAPE', 'FP_SHAPE') or s.GetLayer() != pcbnew.Edge_Cuts:
            continue
        t = s.GetShape()
        if t == pcbnew.SHAPE_T_ARC:
            out.append({'type': 'arc', 'c': mm(s.GetCenter()), 'r': pcbnew.ToMM(s.GetRadius()),
                        'a': mm(s.GetStart()), 'm': mm(s.GetArcMid()), 'b': mm(s.GetEnd()), 'ref': ref})
        elif t == pcbnew.SHAPE_T_CIRCLE:
            out.append({'type': 'circle', 'c': mm(s.GetCenter()), 'r': pcbnew.ToMM(s.GetRadius()), 'ref': ref})
        elif t == pcbnew.SHAPE_T_SEGMENT:
            out.append({'type': 'line', 'a': mm(s.GetStart()), 'b': mm(s.GetEnd()), 'ref': ref})
        elif t == pcbnew.SHAPE_T_RECT:
            out += [{**e, 'ref': ref} for e in rectangle(s)]
        elif t == pcbnew.SHAPE_T_POLY:
            ps = s.GetPolyShape()
            for i in range(ps.OutlineCount()):
                c = chain(ps.Outline(i))
                out += [{**e, 'ref': ref} for e in lines(c + c[:1])]
        elif t == pcbnew.SHAPE_T_BEZIER:
            s.RebuildBezierToSegmentsPointsList(pcbnew.FromMM(error))
            out += [{**e, 'ref': ref} for e in lines([mm(q) for q in s.GetBezierPoints()])]
        else:
            sys.exit(f'an outline shape of type {s.ShowShape()} is not supported')
    return out


def main():
    src, layer_name, error, dst = sys.argv[1:5]
    board = pcbnew.LoadBoard(src)
    layer = board.GetLayerID(layer_name)
    error = float(error)
    pads, footprints, edges = [], [], shapes(board.GetDrawings(), error)
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        footprints.append({'ref': ref, 'pos': mm(fp.GetPosition()), 'rot': fp.GetOrientationDegrees(),
                           'fpid': fp.GetFPIDAsString()})
        edges += shapes(fp.GraphicalItems(), error, ref)
        for pad in fp.Pads():
            e = {'ref': ref, 'num': pad.GetNumber(), 'net': pad.GetNetname(), 'pos': mm(pad.GetPosition()),
                 'npth': pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH, 'size': mm(pad.GetSize(layer)),
                 'angle': pad.GetOrientationDegrees()}
            if pad.IsOnLayer(layer) and not e['npth']:
                ps = pcbnew.SHAPE_POLY_SET()
                pad.TransformShapeToPolygon(ps, layer, 0, pcbnew.FromMM(error), pcbnew.ERROR_INSIDE)
                e['poly'] = [chain(ps.Outline(i)) for i in range(ps.OutlineCount())]
            if pad.HasHole():
                d = pad.GetDrillSize()
                e['drill'] = pcbnew.ToMM(min(d.x, d.y))
                if d.x != d.y:
                    s = pad.GetEffectiveHoleShape().GetSeg()
                    e['slot'] = [mm(s.A), mm(s.B)]
            if 'poly' in e or 'drill' in e:
                pads.append(e)
    ps = pcbnew.SHAPE_POLY_SET()
    board.GetBoardPolygonOutlines(ps, False)
    outline = [[chain(ps.Outline(i))] + [chain(ps.Hole(i, h)) for h in range(ps.HoleCount(i))]
               for i in range(ps.OutlineCount())]
    zones = sum(z.IsOnLayer(layer) and not z.IsTeardropArea() for z in board.Zones())
    ignored = {'copper zones or keep-out areas': zones,
               'vias': sum(t.GetClass() == 'PCB_VIA' for t in board.GetTracks()),
               'locked tracks': sum(t.IsLocked() for t in board.GetTracks())}
    drawn = list(board.GetDrawings()) + [i for fp in board.GetFootprints() for i in fp.GraphicalItems()]
    drawn = sum(i.GetLayer() == layer and not i.m_Uuid.AsString().startswith(OWN) for i in drawn)
    d = board.GetDesignSettings()
    limits = {'copper clearance': pcbnew.ToMM(d.m_MinClearance), 'edge clearance': pcbnew.ToMM(d.m_CopperEdgeClearance),
              'hole clearance': pcbnew.ToMM(d.m_HoleClearance), 'track width': pcbnew.ToMM(d.m_TrackMinWidth)}
    with open(dst, 'w') as f:
        json.dump({'pads': pads, 'footprints': footprints, 'outline': outline, 'edges': edges,
                   'ignored': ignored, 'drawn': drawn, 'limits': limits}, f)


if __name__ == '__main__':
    main()
