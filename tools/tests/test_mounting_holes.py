import math

import design
import gen_lib
from shapely.geometry import Point


def test_petal_hole_is_one_closed_contour(shapes):
    pads, holes, loose, _ = shapes(gen_lib.petal_hole()[1])
    assert not pads and not loose
    assert len(holes) == 1
    hole = holes[0]
    assert hole.contains(Point(0, 0).buffer(3.7 / 2 - 0.02))
    assert max(math.hypot(*p) for p in hole.exterior.coords) < 3.7 / 2 + 1.0 + 0.01


def test_the_post_is_wider_than_the_hole_between_the_slits(shapes):
    hole = shapes(gen_lib.petal_hole()[1])[1][0]
    between = min(math.hypot(*p) for p in hole.exterior.coords)
    assert 2 * between < design.MOUNT_POST_D
