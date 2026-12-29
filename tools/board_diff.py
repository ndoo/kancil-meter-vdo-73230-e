"""Picture of the copper that differs between two boards.

Usage: board_diff.py OLD.kicad_pcb NEW.kicad_pcb OUT.png [--box X0 Y0 X1 Y1] [--names OLD NEW]

Grey copper is in both, orange only in OLD, blue only in NEW.
"""
import argparse
import io
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cairosvg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

CLI = shutil.which('kicad-cli') or '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli'
PAPER, BOTH, OLD, NEW, EDGE = (255, 255, 255), (178, 178, 172), (224, 106, 20), (20, 104, 200), (30, 30, 30)
FONT = '/System/Library/Fonts/Helvetica.ttc'


def layer(board, name, k):
    """Ink of one layer at k pixels per mm, in page coordinates. Outlines are thinner than a pixel."""
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / 'l.svg'
        subprocess.run([CLI, 'pcb', 'export', 'svg', '--layers', name, '--mode-single', '--exclude-drawing-sheet',
                        '--page-size-mode', '0', '--black-and-white', '-o', str(f), board],
                       check=True, capture_output=True)
        s = f.read_text()
    w = float(re.search(r'width="([\d.]+)mm"', s)[1])
    png = cairosvg.svg2png(bytestring=s.encode(), output_width=round(w * k), background_color='white')
    return np.asarray(Image.open(io.BytesIO(png)).convert('L')) < (235 if name == 'Edge.Cuts' else 128)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('old'); ap.add_argument('new'); ap.add_argument('out')
    ap.add_argument('--box', type=float, nargs=4, default=(45, 85, 355, 206))
    ap.add_argument('--names', nargs=2, default=('old', 'new'))
    ap.add_argument('--scale', type=float, default=9.0, help='pixels per mm')
    a = ap.parse_args()
    with ThreadPoolExecutor(3) as ex:
        A, B, E = ex.map(lambda q: layer(*q, a.scale), ((a.old, 'F.Cu'), (a.new, 'F.Cu'), (a.new, 'Edge.Cuts')))
    x0, y0, x1, y1 = (int(v * a.scale) for v in a.box)
    A, B, E = (m[y0:y1, x0:x1] for m in (A, B, E))
    im = np.full((*A.shape, 3), PAPER, np.uint8)
    im[A & B], im[A & ~B], im[B & ~A], im[E] = BOTH, OLD, NEW, EDGE
    im = Image.fromarray(im)
    d, step = ImageDraw.Draw(im, 'RGBA'), 10 if a.box[2] - a.box[0] > 60 else 5
    font = ImageFont.truetype(FONT, 17) if Path(FONT).exists() else ImageFont.load_default(17)
    for v in range(int(-(-a.box[0] // step)) * step, int(a.box[2]) + 1, step):
        p = v * a.scale - x0
        d.line([p, 0, p, im.height], fill=(90, 110, 150, 60)); d.text((p + 3, 2), str(v), fill=(70, 80, 110), font=font)
    for v in range(int(-(-a.box[1] // step)) * step, int(a.box[3]) + 1, step):
        p = v * a.scale - y0
        d.line([0, p, im.width, p], fill=(90, 110, 150, 60)); d.text((3, p + 2), str(v), fill=(70, 80, 110), font=font)
    for i, (c, n) in enumerate(((BOTH, 'in both'), (OLD, 'only in ' + a.names[0]), (NEW, 'only in ' + a.names[1]))):
        x = im.width - 330
        d.rectangle([x, 30 + 28 * i, x + 24, 50 + 28 * i], fill=c)
        d.text((x + 34, 31 + 28 * i), n, fill=EDGE, font=font)
    im.save(a.out)
    mm2 = a.scale ** 2
    print(f'both {(A & B).sum() / mm2:.0f} mm2, only {a.names[0]} {(A & ~B).sum() / mm2:.0f}, '
          f'only {a.names[1]} {(B & ~A).sum() / mm2:.0f}')


if __name__ == '__main__':
    main()
