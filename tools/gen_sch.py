"""Generate the wired schematic from tools/design.py.

Usage: gen_sch.py PROJECT_DIR

Layout: connectors on the left fan out through a staircase into one
horizontal row per signal. Each row has a global label spoke in a common
column, then runs to its lamp (lamp column) or terminal (terminal column).
IGN+ and GND use power symbols; every other net is a drawn wire.
"""
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(__file__))
import design  # noqa: E402
import gen_lib  # noqa: E402
import sexp  # noqa: E402
from sexp import Q  # noqa: E402

NS = uuid.UUID('1f5b8a6e-73c2-4f0e-9e57-0b3c2d1a9e44')
PROJECT = 'kancil-meter-vdo-73230-e'
POWER_LIB = os.environ.get(
    'KICAD_POWER_LIB',
    '/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols/power.kicad_sym')

G = 2.54
ROW = 10.16                 # row pitch
ROW0 = 30.48                # first row
X_CONN = 35.56              # connector symbol origin (pins end at +7.62)
X_STAIR = 53.34             # first staircase column
X_TAP = 81.28               # global label spoke column
X_BUS = 114.3               # ILL bus
X_DIODE = 104.14
X_LAMP = 139.7
X_TRUNK = 180.34            # GAUGE_GND trunk and terminal step column
X_TERM = 195.58             # terminal symbol origin (left pins end at -10.16)

# rows: (connector, pin, net, load); load is a lamp ref, a terminal pin,
# 'ILL' (lamp bus), 'D1' (diode + lamp) or None
J1_ROWS = [(1, 'TURN_R', 'LA4'), (2, 'HI_BEAM', 'LA5'), (3, 'TURN_L', 'LA6'),
           (4, 'ILL', ['LA3', 'LA7', 'LA8', 'LA9', 'LA10']),
           (8, 'COIL_NEG', ('J5', '2')), (10, 'OIL_SW', 'LA1'),
           (12, 'FUEL_SENDER', ('J3', '3')), (14, 'GAUGE_GND', ('J3', '2')),
           (16, 'ALT_L', 'D1')]
J2_ROWS = [(1, 'TEMP_SENDER', ('J4', '3')), (2, 'BRAKE_SW', 'LA11'),
           (3, 'DOOR_1', 'LA12'), (4, 'DOOR_2', None),
           (6, 'SPEED_1', ('J6', '1')), (7, 'SPEED_2', ('J6', '2')),
           (8, 'CHECK_ENG', 'LA13')]
LABEL_SHAPE = {n: 'input' for n in (
    'TURN_R', 'TURN_L', 'HI_BEAM', 'ILL', 'OIL_SW', 'BRAKE_SW', 'CHECK_ENG', 'ALT_L',
    'COIL_NEG', 'DOOR_1', 'DOOR_2')}


def uid(*p):
    return Q(str(uuid.uuid5(NS, '/'.join(map(str, p)))))


def symbol_uuid(ref):
    return str(uuid.uuid5(NS, 'sym/' + ref))


def r2(v):
    return round(v, 2)


def font(j=None, hide=False):
    e = ['effects', ['font', ['size', 1.27, 1.27]]]
    if j:
        e.append(['justify'] + j)
    if hide:
        e.append(['hide', 'yes'])
    return e


def lib_symbols():
    out = {}
    for s in gen_lib.symbols():
        s = list(s)
        name = s[1]
        s[1] = Q('kancil-meter:' + name)
        out['kancil-meter:' + name] = s
    stock = sexp.parse(open(POWER_LIB).read())
    for s in sexp.get(stock, 'symbol'):
        if s[1] in ('GND', 'PWR_FLAG'):
            s = list(s)
            name = s[1]
            s[1] = Q('power:' + name)
            out['power:' + name] = s
    return out


def lib_pins(sym):
    res = {}
    for sub in sexp.get(sym, 'symbol'):
        for p in sexp.get(sub, 'pin'):
            at = sexp.get1(p, 'at')
            res[sexp.get1(p, 'number')[1]] = (float(at[1]), float(at[2]))
    return res


class Sheet:
    def __init__(self, libs, sch_uuid):
        self.libs = libs
        self.sch_uuid = sch_uuid
        self.items = []
        self.symbols = []
        self.used = []
        self.placed = {}
        self.npwr = 0

    def place(self, ref, lib_id, x, y, rot=0, mirror=None, value=None,
              fields=None, nets=None, pwr=False):
        lib = self.libs[lib_id]
        if lib_id not in self.used:
            self.used.append(lib_id)
        su = symbol_uuid(ref)
        node = ['symbol', ['lib_id', Q(lib_id)], ['at', x, y, rot]]
        if mirror:
            node.append(['mirror', mirror])
        node += [['unit', 1], ['body_style', 1],
                 ['exclude_from_sim', 'no' if pwr else 'yes'],
                 ['in_bom', 'no' if pwr or lib_id.endswith('MountingHole') else 'yes'],
                 ['on_board', 'yes'], ['in_pos_files', 'yes'], ['dnp', 'no'],
                 ['uuid', Q(su)]]
        fields = fields or {}
        for pr in sexp.get(lib, 'property'):
            name = pr[1]
            if name.startswith('ki_'):
                continue
            val = {'Reference': ref, 'Value': value or pr[2]}.get(name, pr[2])
            at = sexp.get1(pr, 'at')
            spec = fields.get(name, (float(at[1]), float(at[2])))
            hide = spec == 'hide' or sexp.get1(pr, 'hide')
            if spec == 'hide':
                spec = (float(at[1]), float(at[2]))
            fx, fy = spec[:2]
            if mirror == 'x' and name not in fields:
                fy = -fy
            n = ['property', Q(name), Q(val), ['at', r2(x + fx), r2(y - fy), 0]]
            if hide:
                n.append(['hide', 'yes'])
            n.append(font(spec[2] if len(spec) > 2 else None))
            node.append(n)
        pins = lib_pins(lib)
        for num in pins:
            node.append(['pin', Q(num), ['uuid', uid(ref, 'pin', num)]])
        node.append(['instances', ['project', Q(PROJECT),
                                   ['path', Q('/' + self.sch_uuid), ['reference', Q(ref)],
                                    ['unit', 1]]]])
        self.symbols.append(node)
        pos = {}
        for num, (px, py) in pins.items():
            if rot == 180:
                px, py = -px, -py
            elif rot:
                raise ValueError(rot)
            sy = py if mirror == 'x' else -py
            pos[num] = (r2(x + px), r2(y + sy))
        self.placed[ref] = pos
        if nets is not None:
            for num, p in pos.items():
                if not (num.isdigit() and int(num) in nets):
                    self.items.append(['no_connect', ['at', *p],
                                       ['uuid', uid(ref, 'nc', num)]])
        return pos

    def pin(self, ref, num):
        return self.placed[ref][str(num)]

    def wire(self, *pts):
        pts = [tuple(r2(v) for v in p) for p in pts]
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            self.items.append(['wire', ['pts', ['xy', *a], ['xy', *b]],
                               ['stroke', ['width', 0], ['type', 'default']],
                               ['uuid', uid('wire', *a, *b)]])

    def junction(self, p):
        self.items.append(['junction', ['at', *p], ['diameter', 0],
                           ['color', 0, 0, 0, 0], ['uuid', uid('junction', *p)]])

    def glabel(self, net, p):
        self.items.append(
            ['global_label', Q(net), ['shape', LABEL_SHAPE.get(net, 'passive')], ['at', *p, 0],
             ['fields_autoplaced', 'yes'], font(['left']),
             ['uuid', uid('glabel', net, *p)],
             ['property', Q('Intersheetrefs'), Q('${INTERSHEET_REFS}'),
              ['at', *p, 0], font(['left'], hide=True)]])

    def label(self, net, p):
        self.items.append(['label', Q(net), ['at', *p, 0], ['fields_autoplaced', 'yes'],
                           font(['left', 'bottom']), ['uuid', uid('label', net, *p)]])

    def power(self, kind, p):
        self.npwr += 1
        ref = f'#PWR{self.npwr:02d}' if kind != 'PWR_FLAG' else f'#FLG{self.npwr:02d}'
        lib_id = {'IGN+': 'kancil-meter:IGN+', 'GND': 'power:GND',
                  'PWR_FLAG': 'power:PWR_FLAG'}[kind]
        self.place(ref, lib_id, p[0], p[1], pwr=True)

    def vpower(self, kind, p):
        """Power symbol on one grid of vertical wire from p, in its own direction."""
        q = (p[0], r2(p[1] + (G if kind == 'GND' else -G)))
        self.wire(p, q)
        self.power(kind, q)

    def pin_power(self, kind, p, run=G):
        """Run right from a horizontal pin end, then turn to a power symbol."""
        q = (r2(p[0] + run), p[1])
        self.wire(p, q)
        self.vpower(kind, q)

    def text(self, s, p, size=1.27):
        self.items.append(['text', Q(s), ['exclude_from_sim', 'no'], ['at', *p, 0],
                           ['effects', ['font', ['size', size, size]], ['justify', 'left']],
                           ['uuid', uid('text', s)]])


def main():
    root = sys.argv[1]
    sch_path = os.path.join(root, PROJECT + '.kicad_sch')
    old = sexp.parse(open(sch_path).read())
    sch_uuid = sexp.get1(old, 'uuid')[1]
    sh = Sheet(lib_symbols(), sch_uuid)
    comps = {c[0]: c for c in design.components()}

    def place_comp(ref, x, y, rot=0, mirror=None, fields=None):
        _, sym, fp, value, *_r, nets = comps[ref]
        return sh.place(ref, 'kancil-meter:' + sym, x, y, rot, mirror, value,
                        fields, nets)

    # rows
    rows = []
    y = ROW0
    for conn, spec in (('J1', J1_ROWS), ('J2', J2_ROWS)):
        start = y
        for pin, net, load in spec:
            n = len(load) if isinstance(load, list) else 1
            rows.append((conn, pin, net, load, y))
            y += ROW * n
        if conn == 'J1':
            j1_first = start
    j2_first = rows[len(J1_ROWS)][4]

    # connectors: pin 1 level with the first row
    place_comp('J1', X_CONN, r2(j1_first + 7.5 * G))
    place_comp('J2', X_CONN, r2(j2_first + 4.5 * G))

    lamp_rot = {ref: (180 if p1 == 'IGN+' else 0)
                for ref, _l, _x, _y, _r, p1, _p2 in design.LAMPS}

    def lamp(ref, yy):
        pos = place_comp(ref, X_LAMP, yy, lamp_rot[ref],
                         fields={'Reference': (0, 3.81), 'Value': (0, -3.81)})
        return pos

    def lamp_return(ref, yy):
        """Wire the lamp's far pin to its power symbol; return the near pin."""
        pos = lamp(ref, yy)
        p1, p2 = pos['1'], pos['2']
        near, far = (p2, p1) if lamp_rot[ref] == 180 else (p1, p2)
        sh.pin_power('IGN+' if lamp_rot[ref] == 180 else 'GND', far)
        return near

    # terminals
    j5_y = next(r[4] for r in rows if r[2] == 'COIL_NEG')
    j3_y = next(r[4] for r in rows if r[2] == 'FUEL_SENDER')
    j4_y = next(r[4] for r in rows if r[2] == 'TEMP_SENDER')
    j6_y = next(r[4] for r in rows if r[2] == 'SPEED_1')
    term_fields = {'Reference': (0, 5.08 + 1.27), 'Value': (0, -5.08 - 1.27)}
    place_comp('J5', X_TERM, r2(j5_y + 1.27), fields=term_fields)
    place_comp('J3', X_TERM, r2(j3_y + 1.27), fields=term_fields)
    place_comp('J4', X_TERM, r2(j4_y - 1.27), mirror='x', fields=term_fields)
    place_comp('J6', X_TERM, r2(j6_y + 1.27), fields=term_fields)
    for ref, num, kind in (('J5', 3, 'IGN+'), ('J5', 1, 'GND'), ('J3', 1, 'IGN+'),
                           ('J4', 1, 'IGN+')):
        p = sh.pin(ref, num)
        sh.pin_power(kind, p)

    # staircase fan-out and label spokes
    for conn, spec in (('J1', J1_ROWS), ('J2', J2_ROWS)):
        mine = [r for r in rows if r[0] == conn]
        n = len(mine)
        for k, (_c, pin, net, load, yy) in enumerate(mine):
            p = sh.pin(conn, pin)
            xt = r2(X_STAIR + (n - 1 - k) * G)
            sh.wire(p, (xt, p[1]), (xt, yy), (X_TAP, yy))
            sh.junction((X_TAP, yy))
            sh.wire((X_TAP, yy), (X_TAP, r2(yy + G)), (r2(X_TAP + G), r2(yy + G)))
            sh.glabel(net, (r2(X_TAP + G), r2(yy + G)))

    for conn, pin, net, load, yy in rows:
        start = (X_TAP, yy)
        if isinstance(load, list):                      # ILL bus
            ys = [r2(yy + ROW * i) for i in range(len(load))]
            sh.wire(start, (X_BUS, yy))
            sh.wire((X_BUS, ys[0]), (X_BUS, ys[-1]))
            for i, (ref, ly) in enumerate(zip(load, ys)):
                near = lamp_return(ref, ly)
                sh.wire((X_BUS, ly), near)
                if i < len(load) - 1:
                    sh.junction((X_BUS, ly))
        elif load == 'D1':
            pos = place_comp('D1', X_DIODE, yy, fields={'Reference': (0, 2.54),
                                                        'Value': (0, -2.54)})
            sh.wire(start, pos['1'])
            near = lamp_return('LA2', yy)
            sh.wire(pos['2'], near)
            sh.label('CHARGE_LAMP', (r2(pos['2'][0] + G), yy))
        elif load == 'LA12':                            # DOOR_1 -> lamp -> DOOR_2
            pos = lamp('LA12', yy)
            sh.wire(start, pos['1'])
            corner = (r2(pos['2'][0] + G), yy)
            sh.wire(pos['2'], corner, (corner[0], r2(yy + ROW)))
        elif load is None:                              # DOOR_2 joins LA12 pin 2
            sh.wire(start, (r2(X_LAMP + 5.08 + G), yy))
        elif isinstance(load, str):
            sh.wire(start, lamp_return(load, yy))
        else:
            ref, num = load
            p = sh.pin(ref, num)
            if p[1] == yy:
                sh.wire(start, p)
            else:
                sh.wire(start, (X_TRUNK, yy), (X_TRUNK, p[1]), p)
            if net == 'GAUGE_GND':
                q = sh.pin('J4', 2)
                sh.junction((X_TRUNK, yy))
                sh.wire((X_TRUNK, yy), (X_TRUNK, q[1]), q)

    # supply entry flags
    fy = r2(rows[-1][4] + 2 * ROW)
    for x0, kind in ((X_CONN, 'IGN+'), (r2(X_CONN + 8 * G), 'GND')):
        x1 = r2(x0 + 3 * G)
        sh.wire((x0, fy), (x1, fy))
        sh.vpower(kind, (x0, fy))
        sh.vpower('PWR_FLAG', (x1, fy))
    sh.pin_power('IGN+', sh.pin('J1', 7), 2 * G)
    sh.pin_power('GND', sh.pin('J2', 10), 2 * G)
    sh.text('Global labels mark the meter signals for an expansion connector.',
            (X_TAP, r2(ROW0 - 2.5 * G)))

    # mounting holes
    holes = [c for c in comps.values() if c[1] == 'MountingHole']
    hx, hy = 254.0, 45.72
    sh.text('Friction-lock holes for 4.0 mm housing posts', (r2(hx - 2.54), r2(hy - 7.62)))
    for i, c in enumerate(holes):
        place_comp(c[0], r2(hx + 17.78 * (i % 4)), r2(hy + 10.16 * (i // 4)),
                   fields={'Reference': (2.54, 0, ['left']), 'Value': 'hide'})

    title = ['title_block', ['title', Q('VDO 73230E meter flex (Perodua Kancil)')],
             ['rev', Q('B')], ['company', Q('')],
             ['comment', 1, Q('Nets from the traced rev A copper; lamp pin 1 is positive')]]
    sch = ['kicad_sch', ['version', 20260306], ['generator', Q('eeschema')],
           ['generator_version', Q('10.0')], ['uuid', Q(sch_uuid)],
           ['paper', Q('A3')], title,
           ['lib_symbols'] + [sh.libs[s] for s in sh.used]] + sh.items + sh.symbols + [
        ['sheet_instances', ['path', Q('/'), ['page', Q('1')]]],
        ['embedded_fonts', 'no']]
    with open(sch_path, 'w', encoding='utf-8') as f:
        f.write(sexp.dumps(sch) + '\n')


if __name__ == '__main__':
    main()
