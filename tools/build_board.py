"""Place the library footprints and nets from tools/design.py on the board.

Run with KiCad's bundled Python (needs pcbnew):
  .../KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
      tools/build_board.py PROJECT_DIR [--strip-reva-copper]

Removes the rev A loose hole/pad graphics and bulb footprints that the
library footprints replace, then adds every component from design.py with
its schematic path and pad nets. --strip-reva-copper also removes all
remaining F.Cu graphics (the rev A traces).
"""
import os
import sys
import uuid

import pcbnew

sys.path.insert(0, os.path.dirname(__file__))
import design  # noqa: E402
import gen_lib  # noqa: E402
import sexp  # noqa: E402

NS = uuid.UUID('1f5b8a6e-73c2-4f0e-9e57-0b3c2d1a9e44')
PROJECT = 'kancil-meter-vdo-73230-e'


def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def _layers(n):
    lay = sexp.get1(n, 'layer')
    if lay:
        return {lay[1]}
    lays = sexp.get1(n, 'layers')
    return set(lays[1:]) if lays else set()


def strip(path, strip_cu):
    """Remove rev A items that library footprints and tracks replace."""
    doc = sexp.load(path)

    def drop(it):
        if it.key == 'footprint':
            return 'OSHW' not in it.node[1]
        if it.key == 'zone':
            return sexp.get1(it.node, 'keepout') is not None
        if not it.key.startswith('gr_') or it.key == 'gr_text':
            return False
        lays = _layers(it.node)
        if it.key == 'gr_circle' and lays == {'Edge.Cuts'}:
            return True
        if 'F.Mask' in lays:
            return True
        if strip_cu and 'F.Cu' in lays:
            return True
        if it.key == 'gr_poly' and lays == {'F.SilkS'}:
            return True
        return False
    n = doc.remove(drop)
    sexp.save(doc, path)
    return n


def main():
    root = os.path.abspath(sys.argv[1])
    strip_cu = '--strip-reva-copper' in sys.argv
    path = os.path.join(root, PROJECT + '.kicad_pcb')
    lib = os.path.join(root, 'kancil-meter.pretty')
    removed = strip(path, strip_cu)
    print('removed', removed)
    board = pcbnew.LoadBoard(path)
    for fp in board.GetFootprints():
        if 'OSHW' in fp.GetFPIDAsString():
            fp.SetReference('LOGO1')
            fp.SetBoardOnly(True)
            fp.SetExcludedFromBOM(True)

    nets = {}

    def net(name):
        full = design.net_name(name)
        if full not in nets:
            n = board.FindNet(full)
            if n is None:
                n = pcbnew.NETINFO_ITEM(board, full)
                board.Add(n)
            nets[full] = n
        return nets[full]

    sym_descr = {}
    for sy in gen_lib.symbols():
        for pr in sexp.get(sy, 'property'):
            if pr[1] == 'Description':
                sym_descr[sy[1]] = pr[2]
    for ref, sym, fpname, value, x, y, rot, pinnets in design.components():
        fp = pcbnew.FootprintLoad(lib, fpname)
        if fp is None:
            raise SystemExit('missing footprint ' + fpname)
        fp.SetParent(board)
        fp.SetReference(ref)
        fp.SetValue(value)
        fp.SetField('Description', sym_descr[sym])
        fp.SetFPIDAsString('kancil-meter:' + fpname)
        su = str(uuid.uuid5(NS, 'sym/' + ref))
        fp.SetPath(pcbnew.KIID_PATH('/' + su))
        fp.SetSheetname('Root')
        fp.SetSheetfile(PROJECT + '.kicad_sch')
        board.Add(fp)
        fp.SetPosition(pt(x, y))
        fp.SetOrientationDegrees(rot)
        for pad in fp.Pads():
            num = pad.GetNumber()
            if not num.isdigit():
                continue
            if int(num) in pinnets:
                pad.SetNet(net(pinnets[int(num)]))
            elif sym.startswith('Conn_FPC_'):
                pin = sym[-1] + num
                name = 'unconnected-(%s-%s-Pad%s)' % (ref, pin, num)
                n = board.FindNet(name)
                if n is None:
                    n = pcbnew.NETINFO_ITEM(board, name)
                    board.Add(n)
                pad.SetNet(n)
        if sym == 'Lamp':
            for t in fp.GraphicalItems():
                if t.GetClass() == 'PCB_TEXT' and t.GetText() == '+':
                    t.SetFPRelativePosition(pt(*design.plus_xy(ref)))
                    t.SetTextAngleDegrees(0)
        ref_field = fp.Reference()
        ref_field.SetVisible(False)
    board.BuildConnectivity()
    pcbnew.SaveBoard(path, board)
    print('placed', len(design.components()))


if __name__ == '__main__':
    main()
