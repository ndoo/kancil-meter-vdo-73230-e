"""Check that the board connects the same pads as the fabricated rev A flex.

Usage: check_circuits.py [BOARD.kicad_pcb] [--rev rev-a]

Rev A comes from git. Copper is compared by contact alone, so a wrong net name
in the schematic shows up too. The exit status is 0 when all circuits match.
"""
import argparse
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from shapely.geometry import Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'router/src')]
import netextract  # noqa: E402
import sexp  # noqa: E402
from flexroute import board, config  # noqa: E402

NAME = 'kancil-meter-vdo-73230-e.kicad_pcb'
TOUCH = 0.15      # mm2 of overlap that counts as contact


def circuits(islands, pads):
    """The sets of pads joined by one island, and the pads not on exactly one."""
    on, astray = defaultdict(set), []
    for name, shape in pads.items():
        hit = [k for k, i in enumerate(islands) if i.intersection(shape).area > TOUCH]
        for k in hit:
            on[k].add(name)
        if len(hit) != 1:
            astray.append(name)
    return {frozenset(s) for s in on.values()}, astray


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('board', nargs='?', type=Path, default=ROOT / NAME)
    ap.add_argument('--rev', default='rev-a', help='git revision to compare with')
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as d:
        old = Path(d) / 'old.kicad_pcb'
        old.write_bytes(subprocess.run(['git', '-C', str(ROOT), 'show', f'{a.rev}:{NAME}'],
                                       check=True, capture_output=True).stdout)
        before, _ = netextract.islands(sexp.load(str(old)))
        B = board.read(config.Config(board=a.board.resolve()), Path(d) / 'raw.json')
    k = B['scale']
    pads = {f"{p['ref']}.{p['num']}": Polygon([(x / k, y / k) for x, y in p['poly'][0]]).buffer(0)
            for p in B['pads'] if p.get('poly') and p['num']}
    copper = unary_union([*pads.values(), *netextract.copper_shapes(sexp.load(str(a.board)))])
    A, lost = circuits(before, pads)
    N, _ = circuits(list(getattr(copper, 'geoms', [copper])), pads)
    unused = {p for p in lost if frozenset([p]) in N}
    N -= {frozenset([p]) for p in unused}
    lost = [p for p in lost if p not in unused]
    print(f'{len(A & N)} circuits match {a.rev}, {len(A - N)} missing, {len(N - A)} extra; '
          f'{len(unused)} unused pads')
    for title, group in (('missing', A - N), ('extra', N - A)):
        for s in sorted(map(sorted, group)):
            print(f'  {title}:', *s)
    if lost:
        print(f'  not on exactly one {a.rev} circuit:', *lost)
    return 1 if A != N or lost else 0


if __name__ == '__main__':
    sys.exit(main())
