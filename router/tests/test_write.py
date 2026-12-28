import re

import pytest

from flexroute import write

BOARD = '''(kicad_pcb
	(version 20260206)
	(footprint "a:b"
		(layer "F.Cu")
	)
	(gr_poly
		(pts
			(xy 0 0)
		)
		(layer "F.Cu")
		(net "A")
		(uuid "11111111-1111-4111-8111-111111111111")
	)
	(segment
		(start 0 0)
		(end 1 1)
		(layer "F.Cu")
		(net "A")
	)
	(segment
		(start 0 0)
		(end 1 1)
		(layer "B.Cu")
		(net "A")
	)
	(embedded_fonts no)
)
'''
LAYOUT = {'bands': [{'net': 'A', 'els':
                     [['L', [0, 0], [4, 0]], ['A', [4, 2], 2.0, -1.5707963, 1.5707963]], 'w': [2.0, 1.0]}]}
TRI = [(0, 0), (2, 0), (0, 2)]


def render(text=BOARD, scale=1.0):
    return write.render(text, 'F.Cu', LAYOUT, [('A', TRI)], [('A', TRI)], scale)


def test_only_the_layer_s_own_copper_changes():
    new = render()
    assert '(layer "B.Cu")' in new and '11111111-1111-4111' in new
    assert write.clear(new, 'F.Cu') == write.clear(BOARD, 'F.Cu')
    assert new.count('\t(segment\n') == 2 and new.count('\t(arc\n') == 1


def test_writing_twice_gives_the_same_file():
    assert render(render()) == render()


def test_ids_are_valid_and_unique():
    ids = re.findall(r'uuid "(f1e7[^"]*)"', render())
    assert len(ids) == len(set(ids)) == 4
    assert all(re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', i) for i in ids)


def test_coordinates_return_to_millimetres():
    assert '(end 1 0)' in render(scale=4.0) and '(width 0.5)' in render(scale=4.0)


def test_numbered_nets_of_older_files():
    old = BOARD.replace('\t(footprint', '\t(net 0 "")\n\t(net 7 "A")\n\t(footprint')
    new = render(old)
    assert '(net 7)' in new and '(net_name "A")' in new
    with pytest.raises(write.WriteError, match='net A'):
        render(old.replace('(net 7 "A")', '(net 7 "Z")'))
