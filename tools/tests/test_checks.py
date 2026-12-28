import sys

import board_diff
import check_circuits
import netextract
import numpy as np
import sexp
from PIL import Image
from shapely.geometry import box

PADS = {'J1.1': box(0, 0, 1, 1), 'LA1.1': box(9, 0, 10, 1), 'LA2.1': box(9, 5, 10, 6)}


def groups(*islands):
    found, astray = check_circuits.circuits(list(islands), PADS)
    return {tuple(sorted(s)) for s in found}, astray


def test_pads_on_one_island_are_one_circuit():
    assert groups(box(0, 0, 10, 1), box(9, 5, 10, 6)) == ({('J1.1', 'LA1.1'), ('LA2.1',)}, [])


def test_a_short_and_a_break_change_the_circuits():
    assert groups(box(0, 0, 10, 6)) == ({('J1.1', 'LA1.1', 'LA2.1')}, [])
    broken = groups(box(0, 0, 4, 1), box(5, 0, 10, 1), box(9, 5, 10, 6))
    assert broken == ({('J1.1',), ('LA1.1',), ('LA2.1',)}, [])


def test_pads_off_the_copper_and_grazing_contact_are_reported():
    assert groups(box(0, 0, 9.1, 1)) == ({('J1.1',)}, ['LA1.1', 'LA2.1'])


def track(x0, x1, y):
    return (f'(segment (start {x0} {y}) (end {x1} {y}) (width 1) (layer "F.Cu") (net "A"))'
            f'(segment (start {x0} {y + 20}) (end {x1} {y + 20}) (width 1) (layer "B.Cu") (net "A"))')


def test_touching_tracks_are_one_island_and_other_layers_are_ignored():
    doc = sexp.Doc('(kicad_pcb ' + track(0, 5, 0) + track(5, 9, 0) + track(0, 9, 3) + ')')
    islands, pads = netextract.islands(doc)
    assert len(islands) == 2 and not pads


def test_diff_measures_the_copper_on_each_side(tmp_path, monkeypatch, capsys):
    def layer(board, name, k):
        m = np.zeros((200, 200), bool)
        if name == 'F.Cu':
            m[50:60, 20:60 if board == 'old' else 100] = True
            m[80:90, 20:30] = board == 'old'
        return m
    monkeypatch.setattr(board_diff, 'layer', layer)
    out = tmp_path / 'd.png'
    monkeypatch.setattr(sys, 'argv', ['board_diff.py', 'old', 'new', str(out), '--box', '0', '0', '20', '20',
                                      '--scale', '10'])
    board_diff.main()
    assert capsys.readouterr().out == 'both 4 mm2, only old 1, only new 4\n'
    assert Image.open(out).size == (200, 200)
