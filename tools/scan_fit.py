"""Fit board features to the raw 300 ppi scan pages and rectify them.

Usage: scan_fit.py BOARD.kicad_pcb SCAN.pdf OUTDIR [--px-per-mm N]

Writes OUTDIR/fit.json (transforms, per-feature residuals) and
OUTDIR/{front,back}_rect.png in board coordinates (back mirrored to the
front view so both overlay the F.Cu side).
"""
import argparse
import json
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import sexp  # noqa: E402

SCAN_DPI = 300.0
PPM = SCAN_DPI / 25.4


def board_features(path):
    """Round holes and bulb openings from the board file, in mm."""
    doc = sexp.load(path)
    holes = []
    for it in doc.find('gr_circle'):
        n = it.node
        lay = sexp.get1(n, 'layer')
        if not lay or lay[1] != 'Edge.Cuts':
            continue
        c = sexp.get1(n, 'center')
        e = sexp.get1(n, 'end')
        cx, cy = float(c[1]), float(c[2])
        r = float(np.hypot(float(e[1]) - cx, float(e[2]) - cy))
        holes.append({'kind': 'hole', 'x': cx, 'y': cy, 'r': r})
    for it in doc.find('footprint'):
        n = it.node
        if 'B8.5D' not in n[1] and 'BulbMount' not in n[1]:
            continue
        at = sexp.get1(n, 'at')
        holes.append({'kind': 'bulb', 'x': float(at[1]), 'y': float(at[2]),
                      'r': 4.5})
    return holes


def extract_pages(pdf, outdir):
    base = os.path.join(outdir, 'page')
    subprocess.run(['pdfimages', '-j', pdf, base], check=True,
                   stderr=subprocess.DEVNULL)
    return [base + '-000.jpg', base + '-001.jpg']


def background_mask(img):
    """White scanner lid/background: bright and neutral."""
    im = img.astype(np.int32)
    mn = im.min(2)
    mx = im.max(2)
    m = ((mn > 185) & ((mx - mn) < 40)).astype(np.uint8)
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))


def blobs(mask, min_area=100, max_area=20000):
    n, lab, st, cen = cv2.connectedComponentsWithStats(mask, 4)
    out = []
    h, w = mask.shape
    for i in range(1, n):
        x, y, ww, hh, ar = st[i]
        if ar < min_area or ar > max_area:
            continue
        if x == 0 or y == 0 or x + ww >= w or y + hh >= h:
            continue
        out.append({'cx': cen[i][0], 'cy': cen[i][1], 'w': ww, 'h': hh,
                    'area': ar, 'bbox': (x, y, ww, hh), 'label': i})
    return out, lab


def circle_fit(pts):
    """Algebraic (Kasa) circle fit, returns cx, cy, r."""
    x, y = pts[:, 0], pts[:, 1]
    A = np.c_[2 * x, 2 * y, np.ones(len(x))]
    b = x * x + y * y
    c, *_ = np.linalg.lstsq(A, b, rcond=None)
    r = np.sqrt(c[2] + c[0] ** 2 + c[1] ** 2)
    return c[0], c[1], r


def subpixel_edge(gray, cx, cy, r0, n=180, span=0.6):
    """Edge points on radial profiles around an approximate circle.

    gray: float image where the hole is bright and the board dark.
    Returns edge points (px) where the profile crosses the midpoint level.
    """
    pts = []
    rs = np.linspace(r0 * (1 - span), r0 * (1 + span), 120)
    for a in np.linspace(0, 2 * np.pi, n, endpoint=False):
        xs = cx + rs * np.cos(a)
        ys = cy + rs * np.sin(a)
        prof = cv2.remap(gray, xs.astype(np.float32)[None, :],
                         ys.astype(np.float32)[None, :],
                         cv2.INTER_LINEAR)[0]
        inner = np.median(prof[:15])
        outer = np.median(prof[-15:])
        if inner - outer < 25:
            continue
        mid = 0.5 * (inner + outer)
        below = np.nonzero(prof < mid)[0]
        if not len(below):
            continue
        k = below[0]
        if k == 0:
            continue
        f = (prof[k - 1] - mid) / (prof[k - 1] - prof[k])
        rr = rs[k - 1] + f * (rs[k] - rs[k - 1])
        pts.append((cx + rr * np.cos(a), cy + rr * np.sin(a)))
    return np.array(pts)


def robust_circle(pts, r_hint, iters=4):
    """Circle fit ignoring points off the round part (keys, flats)."""
    cx, cy, r = circle_fit(pts)
    keep = np.ones(len(pts), bool)
    for _ in range(iters):
        d = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
        res = np.abs(d - np.median(d[keep]))
        keep = res < max(1.0, 2.5 * np.median(res))
        if keep.sum() < 12:
            break
        cx, cy, r = circle_fit(pts[keep])
    return cx, cy, r, keep


def similarity(src, dst, w=None):
    """Least-squares similarity (rotation, scale, translation): dst ~ M @ src."""
    if w is None:
        w = np.ones(len(src))
    w = w / w.sum()
    sc = (src * w[:, None]).sum(0)
    dc = (dst * w[:, None]).sum(0)
    s = src - sc
    d = dst - dc
    H = (d * w[:, None]).T @ s
    U, S, Vt = np.linalg.svd(H)
    D = np.eye(2)
    if np.linalg.det(U @ Vt) < 0:
        D[1, 1] = -1
    R = U @ D @ Vt
    k = np.trace(np.diag(S) @ D) / (w * (s ** 2).sum(1)).sum()
    return np.c_[k * R, dc - k * R @ sc]


def apply(M, p):
    return p @ M[:, :2].T + M[:, 2]


def match(feat, det, mirror):
    """Coarse RANSAC on two-point pairs, then iterative refinement."""
    P = np.array([[f['x'], f['y']] for f in feat])
    if mirror:
        P[:, 0] *= -1
    Q = np.array([[d['cx'], d['cy']] for d in det])
    round_idx = [i for i, f in enumerate(feat) if f['kind'] == 'hole']
    best = (0, None)
    far = sorted(((np.linalg.norm(P[a] - P[b]), a, b)
                  for ai, a in enumerate(round_idx)
                  for b in round_idx[ai + 1:]), reverse=True)[:12]
    for dist, a, b in far:
        dpx = dist * PPM
        for i in range(len(Q)):
            for j in range(len(Q)):
                if i == j:
                    continue
                if abs(np.linalg.norm(Q[i] - Q[j]) - dpx) > 15:
                    continue
                M = similarity(P[[a, b]], Q[[i, j]])
                pr = apply(M, P)
                D = np.linalg.norm(pr[:, None] - Q[None], axis=2)
                inl = (D.min(1) < 12).sum()
                if inl > best[0]:
                    best = (inl, M)
    M = best[1]
    if M is None:
        raise RuntimeError('no match')
    for _ in range(5):
        pr = apply(M, P)
        D = np.linalg.norm(pr[:, None] - Q[None], axis=2)
        m = D.argmin(1)
        ok = D.min(1) < 10
        M = similarity(P[ok], Q[m[ok]])
    return M, m, ok, P


def refine(img, det_xy, feat):
    gray = cv2.GaussianBlur(img.min(2).astype(np.float32), (0, 0), 0.7)
    out = []
    for (x, y), f in zip(det_xy, feat):
        pts = subpixel_edge(gray, x, y, f['r'] * PPM)
        if len(pts) < 20:
            out.append(None)
            continue
        cx, cy, r, keep = robust_circle(pts, f['r'] * PPM)
        out.append((cx, cy, r, int(keep.sum())))
    return out


def rectify(img, M, mirror, bbox, ppm_out):
    """Resample a raw page into board coordinates (mm -> px_out)."""
    x0, y0, x1, y1 = bbox
    W = int(round((x1 - x0) * ppm_out))
    H = int(round((y1 - y0) * ppm_out))
    # output px -> board mm -> (mirror) -> scan px
    sx = -1.0 if mirror else 1.0
    B = np.array([[sx / ppm_out, 0, sx * x0], [0, 1 / ppm_out, y0]])
    A = M[:, :2] @ B[:, :2]
    t = M[:, :2] @ B[:, 2] + M[:, 2]
    full = np.c_[A, t]
    return cv2.warpAffine(img, full, (W, H),
                          flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                          borderValue=(255, 255, 255))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('board')
    ap.add_argument('pdf')
    ap.add_argument('outdir')
    ap.add_argument('--px-per-mm', type=float, default=20.0)
    ap.add_argument('--bbox', default='45,85,355,207')
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    feat = board_features(a.board)
    pages = extract_pages(a.pdf, a.outdir)
    bbox = [float(v) for v in a.bbox.split(',')]
    report = {'features': feat, 'pages': {}}
    for name, page, mirror in (('front', pages[0], False),
                               ('back', pages[1], True)):
        img = cv2.imread(page)
        bl, lab = blobs(background_mask(img), 60, 40000)
        M, m, ok, P = match(feat, bl, mirror)
        det_xy = np.array([[bl[i]['cx'], bl[i]['cy']] for i in m])
        ref = refine(img, det_xy, feat)
        good = np.array([ok[i] and ref[i] is not None for i in range(len(feat))])
        Q = np.array([[r[0], r[1]] if r else [np.nan, np.nan] for r in ref])
        # body-only fit: tabs and tongues are free to rotate on the flex
        body = np.array([f['y'] < 186 or 90 < f['x'] < 310 for f in feat])
        sel = good & body
        M = similarity(P[sel], Q[sel])
        k = np.sqrt(abs(np.linalg.det(M[:, :2])))
        Minv = np.linalg.inv(M[:, :2])
        res = (Minv @ (Q - apply(M, P)).T).T
        if mirror:
            res[:, 0] *= -1
        rows = []
        for i, f in enumerate(feat):
            rows.append({
                'kind': f['kind'], 'x': f['x'], 'y': f['y'], 'd': 2 * f['r'],
                'matched': bool(good[i]),
                'dx': None if not good[i] else float(res[i, 0]),
                'dy': None if not good[i] else float(res[i, 1]),
                'scan_d': None if not good[i] else float(2 * ref[i][2] / k),
                'edge_pts': None if not good[i] else ref[i][3],
            })
        rms = float(np.sqrt(np.nanmean((res[sel] ** 2).sum(1))))
        report['pages'][name] = {
            'image': os.path.basename(page), 'mirror': mirror,
            'M': M.tolist(), 'px_per_mm': float(k),
            'dpi': float(k * 25.4),
            'rotation_deg': float(np.degrees(np.arctan2(M[1, 0], M[0, 0]))),
            'body_rms_mm': rms, 'n_body': int(sel.sum()), 'rows': rows}
        rect = rectify(img, M, mirror, bbox, a.px_per_mm)
        cv2.imwrite(os.path.join(a.outdir, f'{name}_rect.png'), rect)
    report['rect'] = {'bbox_mm': bbox, 'px_per_mm': a.px_per_mm}
    with open(os.path.join(a.outdir, 'fit.json'), 'w') as fh:
        json.dump(report, fh, indent=1)
    for name, pg in report['pages'].items():
        print(f"{name}: {pg['dpi']:.2f} dpi, rot {pg['rotation_deg']:.3f}, "
              f"body rms {pg['body_rms_mm']:.3f} mm over {pg['n_body']}")
    print(f"{'kind':5} {'x':>7} {'y':>7} {'d':>5} | "
          f"{'F dx':>6} {'F dy':>6} {'F d':>5} | {'B dx':>6} {'B dy':>6} {'B d':>5}")
    F = report['pages']['front']['rows']
    Bk = report['pages']['back']['rows']
    fmt = lambda v: '   -  ' if v is None else f'{v:+6.2f}'
    fmd = lambda v: '  -  ' if v is None else f'{v:5.2f}'
    for f, b in zip(F, Bk):
        print(f"{f['kind']:5} {f['x']:7.2f} {f['y']:7.2f} {f['d']:5.2f} | "
              f"{fmt(f['dx'])} {fmt(f['dy'])} {fmd(f['scan_d'])} | "
              f"{fmt(b['dx'])} {fmt(b['dy'])} {fmd(b['scan_d'])}")


if __name__ == '__main__':
    main()
