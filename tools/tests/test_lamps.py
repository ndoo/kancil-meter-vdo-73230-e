import design
import gen_lib


def test_contacts_keep_their_distance_from_the_opening(shapes):
    pads, openings, loose, lines = shapes(gen_lib.bulb_mount()[1])
    assert sorted(pads) == ['1', '2']
    assert len(openings) == 1 and not loose
    for p in pads.values():
        assert min(p.distance(s) for s in lines) >= gen_lib.EDGE_GAP - 5e-3
        assert not p.intersects(openings[0])


def test_the_mark_is_on_the_side_of_pad_1(shapes):
    pads = shapes(gen_lib.bulb_mount()[1])[0]
    for ref in (None, *design.PLUS_DEG):
        assert design.plus_xy(ref)[1] * pads['1'].centroid.y > 0
