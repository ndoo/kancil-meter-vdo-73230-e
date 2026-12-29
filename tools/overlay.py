"""Render board layers over the rectified scan.

Usage: overlay.py BOARD.kicad_pcb FITDIR OUT.png [--layers F.Cu,Edge.Cuts]
                  [--crop x0,y0,x1,y1] [--page front|back] [--alpha 0.6]
"""
import argparse
import io
import json
import os
import re
import subprocess
import tempfile

import cairosvg
import cv2
import numpy as np
from PIL import Image

KICAD_CLI = '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli'


def render_layers(board, layers, ppm):
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, 'b.svg')
        subprocess.run([KICAD_CLI, 'pcb', 'export', 'svg', '--layers', layers,
                        '--mode-single', '--exclude-drawing-sheet',
                        '--page-size-mode', '0', '-o', out, board],
                       check=True, capture_output=True)
        svg = open(out).read()
    m = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm"', svg)
    w_mm, h_mm = float(m.group(1)), float(m.group(2))
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=int(w_mm * ppm),
                           output_height=int(h_mm * ppm))
    return np.array(Image.open(io.BytesIO(png)).convert('RGBA'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('board')
    ap.add_argument('fitdir')
    ap.add_argument('out')
    ap.add_argument('--layers', default='F.Cu,Edge.Cuts')
    ap.add_argument('--crop', default=None)
    ap.add_argument('--page', default='front')
    ap.add_argument('--alpha', type=float, default=0.55)
    a = ap.parse_args()
    fit = json.load(open(os.path.join(a.fitdir, 'fit.json')))
    bx0, by0, bx1, by1 = fit['rect']['bbox_mm']
    ppm = fit['rect']['px_per_mm']
    scan = cv2.cvtColor(cv2.imread(os.path.join(a.fitdir, f'{a.page}_rect.png')),
                        cv2.COLOR_BGR2RGB).astype(np.float32)
    lay = render_layers(a.board, a.layers, ppm)
    lay = lay[int(by0 * ppm):int(by0 * ppm) + scan.shape[0],
              int(bx0 * ppm):int(bx0 * ppm) + scan.shape[1]].astype(np.float32)
    al = lay[..., 3:4] / 255.0 * a.alpha
    out = scan * (1 - al) + lay[..., :3] * al
    if a.crop:
        x0, y0, x1, y1 = [float(v) for v in a.crop.split(',')]
        out = out[int((y0 - by0) * ppm):int((y1 - by0) * ppm),
                  int((x0 - bx0) * ppm):int((x1 - bx0) * ppm)]
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(a.out)


if __name__ == '__main__':
    main()
