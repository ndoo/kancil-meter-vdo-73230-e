import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(TOOLS), str(TOOLS.parent / 'router/src')]
import geom  # noqa: E402
import netextract  # noqa: E402
import sexp  # noqa: E402
from shapely.geometry import LineString  # noqa: E402
from shapely.ops import polygonize, unary_union  # noqa: E402


@pytest.fixture
def root():
    return TOOLS.parent


@pytest.fixture
def shapes():
    """Pads by number, and the closed cutouts, of a generated footprint."""
    def read(node):
        doc = sexp.Doc(sexp.dumps(['kicad_pcb', node[:2] + [['at', 0, 0]] + node[2:]]))
        pads = {num: g for _, num, g in netextract.footprint_pads(doc)}
        lines = []
        for item in node:
            for _, path in geom.primitive_paths(item, 'Edge.Cuts', step=0.05) if isinstance(item, list) else ():
                start, end = (tuple(map(float, sexp.get1(item, k)[1:3])) for k in ('start', 'end'))
                lines.append(LineString([start, *path[1:-1].tolist(), end]))
        ends = [p for s in lines for p in (s.coords[0], s.coords[-1])]
        return pads, list(polygonize(unary_union(lines))), [p for p in ends if ends.count(p) != 2], lines
    return read
