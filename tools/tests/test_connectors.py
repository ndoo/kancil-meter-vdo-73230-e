import gen_lib
import pytest
from shapely.ops import unary_union

CONNECTORS = [(gen_lib.edge_conn_a, 16), (gen_lib.edge_conn_b, 10)]


@pytest.mark.parametrize('make, count', CONNECTORS)
def test_fingers_keep_their_distance_from_the_cutout(shapes, make, count):
    pads, cutouts, loose, lines = shapes(make()[1])
    assert len(pads) == count
    assert len(cutouts) == 1 and not loose
    assert unary_union(list(pads.values())).distance(unary_union(lines)) >= gen_lib.EDGE_GAP - 1e-3
    assert not any(cutouts[0].intersects(p) for p in pads.values())


@pytest.mark.parametrize('make, count', CONNECTORS)
def test_fingers_are_on_the_plug_s_pitch(shapes, make, count):
    pads = shapes(make()[1])[0]
    xs = sorted(p.centroid.x for p in pads.values())
    assert all((b - a) / 3 == pytest.approx(round((b - a) / 3), abs=1e-3) for a, b in zip(xs, xs[1:]))
