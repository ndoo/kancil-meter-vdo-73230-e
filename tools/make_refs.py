"""Write board-aligned reference images and embed them in the board.

Usage: make_refs.py BOARD.kicad_pcb FITDIR [--embed]

Resamples the raw scan pages once (scan_fit transform) at the scan's own
300 ppi into board coordinates, masks them with the Edge.Cuts outline, and
writes references/vdo-73230-e-{front,back}.png. With --embed, replaces the
board's reference images: front on User.1, back (mirrored to the front view)
on User.2.
"""
import base64
import io
import json
import os
import sys
import uuid

import cv2
import numpy as np
from PIL import Image
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

sys.path.insert(0, os.path.dirname(__file__))
import geom  # noqa: E402
import scan_fit  # noqa: E402
import sexp  # noqa: E402

PPI = 300.0
PPM = PPI / 25.4


def outline_polygon(doc):
    lines = []
    for _, p in geom.board_paths(doc, 'Edge.Cuts', step=0.1):
        q = np.round(p, 3)
        lines.append(LineString(q))
    merged = unary_union(lines)
    polys = list(polygonize(merged))
    polys.sort(key=lambda g: g.area, reverse=True)
    outer = polys[0]
    body = outer
    for h in polys[1:]:
        if outer.contains(h.representative_point()):
            body = body.difference(h)
    return body


def mask_image(poly, bbox, ppm, shape):
    x0, y0 = bbox[:2]
    m = np.zeros(shape, np.uint8)
    geoms = getattr(poly, 'geoms', [poly])
    for g in geoms:
        ext = np.array(g.exterior.coords)
        cv2.fillPoly(m, [np.round(np.c_[(ext[:, 0] - x0) * ppm,
                                        (ext[:, 1] - y0) * ppm] * 16)
                         .astype(np.int32)], 255, cv2.LINE_AA, shift=4)
        for r in g.interiors:
            a = np.array(r.coords)
            cv2.fillPoly(m, [np.round(np.c_[(a[:, 0] - x0) * ppm,
                                            (a[:, 1] - y0) * ppm] * 16)
                             .astype(np.int32)], 0, cv2.LINE_AA, shift=4)
    return m


def image_node(png_bytes, cx, cy, layer):
    b64 = base64.b64encode(png_bytes).decode()
    rows = [sexp.Q(b64[i:i + 76]) for i in range(0, len(b64), 76)]
    return ['image', ['at', cx, cy], ['layer', sexp.Q(layer)], ['scale', 1],
            ['locked', 'yes'], ['uuid', sexp.Q(str(uuid.uuid4()))],
            ['data'] + rows]


def main():
    board, fitdir = sys.argv[1:3]
    embed = '--embed' in sys.argv
    root = os.path.dirname(os.path.abspath(board))
    fit = json.load(open(os.path.join(fitdir, 'fit.json')))
    bbox = [45.0, 85.0, 355.0, 210.0]
    doc = sexp.load(board)
    poly = outline_polygon(doc)
    out = {}
    for name in ('front', 'back'):
        pg = fit['pages'][name]
        img = cv2.imread(os.path.join(fitdir, pg['image']))
        rect = scan_fit.rectify(img, np.array(pg['M']), pg['mirror'], bbox, PPM)
        a = mask_image(poly, bbox, PPM, rect.shape[:2])
        rgba = np.dstack([cv2.cvtColor(rect, cv2.COLOR_BGR2RGB), a])
        im = Image.fromarray(rgba, 'RGBA')
        path = os.path.join(root, 'references', f'vdo-73230-e-{name}.png')
        im.save(path, dpi=(PPI, PPI), optimize=True)
        buf = io.BytesIO()
        im.quantize(256, method=Image.Quantize.FASTOCTREE,
                    dither=Image.Dither.FLOYDSTEINBERG).save(
            buf, 'PNG', dpi=(PPI, PPI), optimize=True)
        out[name] = buf.getvalue()
        print(path, im.size, len(out[name]) // 1024, 'KiB')
    if embed:
        cx = (bbox[0] + bbox[2]) / 2
        cy = (bbox[1] + bbox[3]) / 2
        doc.remove(lambda it: it.key == 'image')
        doc.add(image_node(out['front'], cx, cy, 'User.1'), before_key='gr_arc')
        doc.add(image_node(out['back'], cx, cy, 'User.2'), before_key='gr_arc')
        layers = next(it for it in doc.items if it.key == 'layers')
        if 'User.2' not in layers.text:
            n = layers.node
            n.append(['41', sexp.Q('User.2'), 'user'])
            layers.set(n)
        sexp.save(doc, board)


if __name__ == '__main__':
    main()
