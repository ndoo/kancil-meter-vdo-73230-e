"""Compare Edge.Cuts with the board edge in the rectified scans.

Usage: edge_check.py BOARD.kicad_pcb FITDIR OUT_PREFIX

For each Edge.Cuts primitive, sample points and search along the normal for
the board/background transition in front_rect.png and back_rect.png.
Reports per-primitive median signed offset (mm, + = scan edge lies on the
outward side of the drawn edge, i.e. the cut should move outward from the
board material) on both pages, and writes overlay PNGs.
"""
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import geom  # noqa: E402
import sexp  # noqa: E402


def material_mask(img):
    im = img.astype(np.int32)
    mn = im.min(2)
    mx = im.max(2)
    bg = (mn > 185) & ((mx - mn) < 40)
    m = (~bg).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    return m


def main():
    board, fitdir, out = sys.argv[1:4]
    fit = json.load(open(os.path.join(fitdir, 'fit.json')))
    x0, y0, _, _ = fit['rect']['bbox_mm']
    ppm = fit['rect']['px_per_mm']
    doc = sexp.load(board)
    paths = geom.board_paths(doc, 'Edge.Cuts', step=0.5)
    pages = {}
    for name in ('front', 'back'):
        img = cv2.imread(os.path.join(fitdir, f'{name}_rect.png'))
        m = cv2.GaussianBlur(material_mask(img).astype(np.float32), (0, 0), 1.0)
        pages[name] = (img, m)
    rng = np.linspace(-2.0, 2.0, 161)
    rows = []
    for tag, p in paths:
        if len(p) < 2:
            continue
        res = {}
        for name, (img, m) in pages.items():
            offs = []
            for i in range(len(p)):
                a = p[max(i - 1, 0)]
                b = p[min(i + 1, len(p) - 1)]
                t = b - a
                if np.linalg.norm(t) == 0:
                    continue
                t = t / np.linalg.norm(t)
                nrm = np.array([-t[1], t[0]])
                q = p[i] + rng[:, None] * nrm
                px = ((q[:, 0] - x0) * ppm).astype(np.float32)
                py = ((q[:, 1] - y0) * ppm).astype(np.float32)
                v = cv2.remap(m, px[None], py[None], cv2.INTER_LINEAR)[0]
                # which side is material: decide by profile ends
                if abs(v[0] - v[-1]) < 0.6:
                    continue
                inside_neg = v[0] > v[-1]
                cross = np.nonzero(np.diff(np.sign(v - 0.5)))[0]
                if not len(cross):
                    continue
                k = cross[np.argmin(np.abs(rng[cross]))]
                f = (0.5 - v[k]) / (v[k + 1] - v[k])
                d = rng[k] + f * (rng[k + 1] - rng[k])
                # positive = scan edge outward from material
                offs.append(d if inside_neg else -d)
            res[name] = (float(np.median(offs)) if len(offs) >= 3 else None,
                         len(offs))
        c = p.mean(0)
        rows.append({'tag': tag, 'cx': float(c[0]), 'cy': float(c[1]),
                     'len': float(np.sum(np.linalg.norm(np.diff(p, axis=0), axis=1))),
                     'front': res['front'][0], 'back': res['back'][0],
                     'nf': res['front'][1], 'nb': res['back'][1],
                     'start': p[0].tolist(), 'end': p[-1].tolist()})
    json.dump(rows, open(out + '.json', 'w'), indent=1)
    for name, (img, m) in pages.items():
        ov = img.copy()
        for tag, p in paths:
            q = np.c_[(p[:, 0] - x0) * ppm, (p[:, 1] - y0) * ppm]
            cv2.polylines(ov, [np.round(q * 4).astype(np.int32)], False,
                          (0, 0, 255), 1, cv2.LINE_AA, shift=2)
        cv2.imwrite(f'{out}_{name}.png', ov)
    fmt = lambda v: '   -  ' if v is None else f'{v:+6.2f}'
    for r in sorted(rows, key=lambda r: (r['cy'] // 20, r['cx'])):
        flag = ''
        if r['front'] is not None and r['back'] is not None:
            if abs(r['front']) > 0.2 and abs(r['back']) > 0.2 and \
                    np.sign(r['front']) == np.sign(r['back']) and \
                    abs(r['front'] - r['back']) < 0.15:
                flag = ' <<'
        print(f"{r['tag'][:28]:28} c=({r['cx']:6.1f},{r['cy']:6.1f}) "
              f"L={r['len']:5.1f}  F {fmt(r['front'])}  B {fmt(r['back'])}"
              f"  ({r['start'][0]:.2f},{r['start'][1]:.2f})->"
              f"({r['end'][0]:.2f},{r['end'][1]:.2f}){flag}")


if __name__ == '__main__':
    main()
