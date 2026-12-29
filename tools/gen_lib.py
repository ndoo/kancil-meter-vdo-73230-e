"""Generate the project footprint and symbol libraries.

Usage: gen_lib.py PROJECT_DIR

Writes kancil-meter.pretty/*.kicad_mod, kancil-meter.kicad_sym,
fp-lib-table and sym-lib-table.
"""
import math
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(__file__))
import design  # noqa: E402
import sexp  # noqa: E402
from sexp import Q  # noqa: E402

NS = uuid.UUID('6c0d5a52-3c56-4b39-9d55-7a1f4c0e2b11')
FP_VERSION = '20260206'
SYM_VERSION = '20251024'


def uid(*parts):
    return Q(str(uuid.uuid5(NS, '/'.join(map(str, parts)))))


def r4(v):
    return round(float(v), 4)


def font(size=1.0, thick=0.15):
    return ['effects', ['font', ['size', size, size], ['thickness', thick]]]


def prop(name, value, x, y, layer, fp, hide=False, size=1.0):
    n = ['property', Q(name), Q(value), ['at', x, y, 0]]
    if name not in ('Reference', 'Value'):
        n.append(['unlocked', 'yes'])
    n += [['layer', Q(layer)]]
    if hide:
        n.append(['hide', 'yes'])
    n += [['uuid', uid(fp, 'prop', name)], font(size, 0.15)]
    return n


def stroke(w):
    return ['stroke', ['width', w], ['type', 'solid']]


def fp_line(fp, a, b, layer, w, k):
    return ['fp_line', ['start', r4(a[0]), r4(a[1])], ['end', r4(b[0]), r4(b[1])],
            stroke(w), ['layer', Q(layer)], ['uuid', uid(fp, 'l', k)]]


def fp_arc(fp, a, m, b, layer, w, k):
    return ['fp_arc', ['start', r4(a[0]), r4(a[1])], ['mid', r4(m[0]), r4(m[1])],
            ['end', r4(b[0]), r4(b[1])], stroke(w), ['layer', Q(layer)],
            ['uuid', uid(fp, 'a', k)]]


def fp_circle(fp, c, r, layer, w, k, fill=False):
    return ['fp_circle', ['center', r4(c[0]), r4(c[1])],
            ['end', r4(c[0] + r), r4(c[1])], stroke(w),
            ['fill', 'yes' if fill else 'no'], ['layer', Q(layer)],
            ['uuid', uid(fp, 'c', k)]]


def fp_rect(fp, a, b, layer, w, k, fill=False):
    return ['fp_rect', ['start', r4(a[0]), r4(a[1])], ['end', r4(b[0]), r4(b[1])],
            stroke(w), ['fill', 'yes' if fill else 'no'], ['layer', Q(layer)],
            ['uuid', uid(fp, 'r', k)]]


def fp_poly(fp, pts, layer, w, k, fill=True):
    return ['fp_poly', ['pts'] + [['xy', r4(x), r4(y)] for x, y in pts],
            stroke(w), ['fill', 'yes' if fill else 'no'], ['layer', Q(layer)],
            ['uuid', uid(fp, 'p', k)]]


def fp_text(fp, text, x, y, layer, k, size=1.0, thick=0.15, rot=0):
    return ['fp_text', 'user', Q(text), ['at', x, y, rot], ['layer', Q(layer)],
            ['uuid', uid(fp, 't', k)], font(size, thick)]


def pad_rect(fp, num, x, y, w, h, k, rot=0, layers=('F.Cu', 'F.Mask')):
    return ['pad', Q(num), 'smd', 'rect', ['at', r4(x), r4(y), rot],
            ['size', r4(w), r4(h)], ['layers'] + [Q(l) for l in layers],
            ['uuid', uid(fp, 'pad', k)]]


def pad_npth(fp, x, y, d, k):
    return ['pad', Q(''), 'np_thru_hole', 'circle', ['at', r4(x), r4(y)],
            ['size', d, d], ['drill', d], ['layers', Q('*.Cu'), Q('*.Mask')],
            ['uuid', uid(fp, 'npth', k)]]


def pad_custom(fp, num, x, y, prims, k, rot=0, anchor=0.5):
    return ['pad', Q(num), 'smd', 'custom', ['at', r4(x), r4(y), rot],
            ['size', anchor, anchor], ['layers', Q('F.Cu'), Q('F.Mask')],
            ['options', ['clearance', 'outline'], ['anchor', 'circle']],
            ['primitives'] + prims, ['uuid', uid(fp, 'pad', k)]]


def ring_pad(fp, num, cx, cy, r_in, r_out, k):
    """Annular contact pad around a hole, anchored on the ring."""
    rc = (r_in + r_out) / 2
    w = r_out - r_in
    prim = ['gr_circle', ['center', r4(-rc), 0], ['end', 0, 0], ['width', r4(w)],
            ['fill', 'no']]
    return pad_custom(fp, num, cx + rc, cy, [prim], k, anchor=min(w, 1.0))


def footprint(name, descr, tags, body, attr=None, ref_y=-3.0, val_y=3.0,
              extra_attrs=()):
    n = ['footprint', Q(name), ['version', FP_VERSION],
         ['generator', Q('kancil-tools')], ['layer', Q('F.Cu')],
         ['descr', Q(descr)], ['tags', Q(tags)],
         prop('Reference', 'REF**', 0, ref_y, 'F.SilkS', name, hide=True),
         prop('Value', name, 0, val_y, 'F.Fab', name),
         prop('Datasheet', '', 0, 0, 'F.Fab', name, hide=True),
         prop('Description', descr, 0, 0, 'F.Fab', name, hide=True)]
    if attr:
        n.append(['attr'] + list(attr))
    n += list(extra_attrs)
    n += body
    n.append(fp_text(name, '${REFERENCE}', 0, 0, 'F.Fab', 'ref'))
    n.append(['embedded_fonts', 'no'])
    return n


# ---------------------------------------------------------------- bulb mount

R_HOLE = 4.5
R_KEY = 6.25
KEY_HW = 2.0
EDGE_GAP = 0.3      # contact copper to the opening, JLCPCB's flex limit
R_PAD_IN = R_HOLE + EDGE_GAP
R_PAD_OUT = 6.6
PAD_Y_EDGE = KEY_HW + EDGE_GAP


def bulb_outline(fp):
    xk = math.sqrt(R_HOLE ** 2 - KEY_HW ** 2)
    xe = math.sqrt(R_KEY ** 2 - KEY_HW ** 2)
    b = []
    b.append(fp_arc(fp, (-xk, -KEY_HW), (0, -R_HOLE), (xk, -KEY_HW), 'Edge.Cuts', 0.05, 1))
    b.append(fp_arc(fp, (xk, KEY_HW), (0, R_HOLE), (-xk, KEY_HW), 'Edge.Cuts', 0.05, 2))
    for s in (1, -1):
        b.append(fp_line(fp, (s * xk, -KEY_HW), (s * xe, -KEY_HW), 'Edge.Cuts', 0.05, f'k{s}a'))
        b.append(fp_line(fp, (s * xk, KEY_HW), (s * xe, KEY_HW), 'Edge.Cuts', 0.05, f'k{s}b'))
        b.append(fp_arc(fp, (s * xe, -s * KEY_HW), (s * R_KEY, 0), (s * xe, s * KEY_HW),
                        'Edge.Cuts', 0.05, f'k{s}c'))
    return b


def bulb_pad_prims(oy):
    xi, xo = (math.sqrt(r * r - PAD_Y_EDGE ** 2) for r in (R_PAD_IN, R_PAD_OUT))
    y = -PAD_Y_EDGE
    pts = ['pts',
           ['arc', ['start', r4(xo), r4(y - oy)], ['mid', 0, r4(-R_PAD_OUT - oy)],
            ['end', r4(-xo), r4(y - oy)]],
           ['arc', ['start', r4(-xi), r4(y - oy)],
            ['mid', 0, r4(-R_PAD_IN - oy)], ['end', r4(xi), r4(y - oy)]]]
    return [['gr_poly', pts, ['width', 0], ['fill', 'yes']]]


def bulb_courtyard():
    """0.5 mm around the 12 mm lamp base, and 0.5 mm around each contact."""
    gap, base = 0.5, 6.5
    corner = math.asin(PAD_Y_EDGE / R_PAD_OUT)
    cx, cy = R_PAD_OUT * math.cos(corner), R_PAD_OUT * math.sin(corner)
    # where the rounded contact corner meets the lamp base
    meet = corner - math.acos((base ** 2 + R_PAD_OUT ** 2 - gap ** 2) / (2 * base * R_PAD_OUT))
    start = math.atan2(base * math.sin(meet) - cy, base * math.cos(meet) - cx)

    def arc(x, y, r, a, b, n):
        steps = [a + (b - a) * k / n for k in range(n)]
        return [(x + r * math.cos(t), y + r * math.sin(t)) for t in steps]
    quarter = (arc(0, 0, base, 0, meet, 3) + arc(cx, cy, gap, start, corner, 6)
               + arc(0, 0, R_PAD_OUT + gap, corner, math.pi / 2, 18))
    half = quarter + [(0, R_PAD_OUT + gap)] + [(-x, y) for x, y in reversed(quarter)]
    ring = half + [(x, -y) for x, y in reversed(half[1:-1])]
    return [(round(x, 2) + 0.0, round(y, 2) + 0.0) for x, y in ring]


def bulb_mount():
    fp = 'BulbMount_B8.5D_Twist'
    oy = -5.7
    body = bulb_outline(fp)
    body.append(pad_custom(fp, '1', 0, oy, bulb_pad_prims(oy), 1))
    body.append(pad_custom(fp, '2', 0, -oy, bulb_pad_prims(oy), 2, rot=180))
    body.append(fp_circle(fp, (0, 0), R_PAD_OUT, 'F.Mask', 0, 'mask', fill=True))
    body.append(fp_text(fp, '+', *design.plus_xy(), 'F.SilkS', 'plus', 1.5, 0.25))
    crt = fp_poly(fp, bulb_courtyard(), 'F.CrtYd', 0.05, 'crt', fill=False)
    crt[-1] = ['uuid', uid(fp, 'c', 'crt')]
    body.append(crt)
    body.append(fp_circle(fp, (0, 0), R_HOLE, 'F.Fab', 0.1, 'fab'))
    return fp, footprint(
        fp, 'Polarized twist-lock B8.5d bulb holder opening with two contact '
        'pads, pad 1 positive, marked +; 9.0 mm opening, 4.0 mm keys to 12.5 mm',
        'bulb holder twist lock B8.5d T5 instrument cluster', body,
        attr=('allow_soldermask_bridges',), ref_y=-8.0, val_y=8.0)


# ---------------------------------------------------------------- connectors

FINGER_W = 2.0
FINGER_SETBACK = EDGE_GAP
FINGER_ROOT = 12.25
FINGER_L = FINGER_ROOT - FINGER_SETBACK
COVERLAY_LAP = 0.5  # over the finger roots; JLCPCB asks for more than 0.3
CONTACTS_A = [24 - 3 * i for i in range(8)] + [-3 - 3 * i for i in range(8)]
CONTACTS_B = [27 - 3 * i for i in range(10)]

# plug nose at the mating face, mm from the contact centre (S-24071, S-24106)
NOSE_H = 11.6
NOSE_STEP = 4.0
NOSE_BASE = FINGER_ROOT
PLUGS = {'6158-9616': dict(wide=58.5, top=52.6, latch=(-10.95, -1.05),
                           ribs=((-15.45, -13.95), (2.0, 3.5))),
         '6158-8610': dict(wide=37.5, top=31.4, latch=(-6.95, 2.95),
                           ribs=((-11.45, -9.95), (5.9, 7.4)))}


def plug_nose(fp, part, cx):
    """Outline of the mating plug's nose, which the housing recess receives."""
    d = PLUGS[part]
    y1 = NOSE_BASE
    y0 = y1 - NOSE_H
    ys, yr = y0 + NOSE_STEP, y0 - NOSE_STEP
    w, t = d['wide'] / 2, d['top'] / 2
    pts = [(-w, y1), (-w, ys), (-t, ys), (-t, y0)]
    for a, b in d['ribs']:
        pts += [(a, y0), (a, yr), (b, yr), (b, y0)]
    pts += [(t, y0), (t, ys), (w, ys), (w, y1), (-w, y1)]
    la, lb = d['latch']
    latch = [(la, y0), (la, yr), (lb, yr), (lb, y0)]
    out = []
    for name, path in (('nose', pts), ('latch', latch)):
        for i, (a, b) in enumerate(zip(path, path[1:])):
            out.append(fp_line(fp, (cx + a[0], a[1]), (cx + b[0], b[1]),
                               'Dwgs.User', 0.1, f'{name}{i}'))
    out.append(fp_text(fp, f'{part} plug nose', cx, y1 - 1.0, 'Dwgs.User',
                       'nose', 0.8, 0.1))
    return out


# flex cutout; depths, clearances and radii follow the scan of the original flex
TONGUE_MARGIN = 0.5       # tongue edge beyond the outer finger's side
TONGUE_R = 0.5
SLIT_END = 12.0           # end of a slit between contact groups
SHOULDER_Y = -1.75
SHOULDER_R = 5.0
NOTCH_W = 20.0            # latch notch, across its far side
NOTCH_SLOPE = 0.6
CUTOUTS = {'6158-9616': dict(side=0.25, notch=5.0, notch_r=2.0, end=14.25),
           '6158-8610': dict(side=0.75, notch=4.07, notch_r=1.0, end=14.5)}


def corner_arc(a, p, b, r):
    """Start, middle and end of the fillet of radius r at p, from a to b."""
    (ux, uy), (vx, vy) = (((q[0] - p[0]) / math.dist(p, q),
                           (q[1] - p[1]) / math.dist(p, q)) for q in (a, b))
    half = math.acos(ux * vx + uy * vy) / 2
    t = r / math.tan(half)
    m = (r / math.sin(half) - r) / math.hypot(ux + vx, uy + vy)
    return ((p[0] + ux * t, p[1] + uy * t),
            (p[0] + (ux + vx) * m, p[1] + (uy + vy) * m),
            (p[0] + vx * t, p[1] + vy * t))


def tongues(contacts):
    """X range of each tongue, left to right; a gap over one pitch splits them."""
    xs = sorted(contacts)
    pitch = min(b - a for a, b in zip(xs, xs[1:]))
    groups = [[xs[0]]]
    for a, b in zip(xs, xs[1:]):
        if b - a > pitch:
            groups.append([])
        groups[-1].append(b)
    m = FINGER_W / 2 + TONGUE_MARGIN
    return [(g[0] - m, g[-1] + m) for g in groups]


def flex_cutout(fp, part, contacts):
    """Slot that frees the contact tongues and clears the plug and its latch."""
    d, c = PLUGS[part], CUTOUTS[part]
    cx = (min(contacts) + max(contacts)) / 2
    wall = d['wide'] / 2 + c['side']
    x0, x1 = cx - wall, cx + wall
    lc = cx + sum(d['latch']) / 2
    top, base = NOTCH_W / 2, NOTCH_W / 2 + NOTCH_SLOPE * c['notch']
    yn = SHOULDER_Y - c['notch']
    rn = c['notch_r']
    ts = tongues(contacts)

    def channel(a, b, end):
        r = (b - a) / 2
        return (b, end - r), (a + r, end), (a, end - r)
    path = [((x0, c['end']), None), ((x0, SHOULDER_Y), SHOULDER_R),
            ((lc - base, SHOULDER_Y), rn), ((lc - top, yn), rn),
            ((lc + top, yn), rn), ((lc + base, SHOULDER_Y), rn),
            ((x1, SHOULDER_Y), SHOULDER_R), ((x1, c['end']), None)]
    arcs = [corner_arc(path[i - 1][0], p, path[i + 1][0], r)
            for i, (p, r) in enumerate(path) if r]
    right = x1
    for i in reversed(range(len(ts))):
        a, b = ts[i]
        arcs.append(channel(b, right, c['end'] if i == len(ts) - 1 else SLIT_END))
        arcs.append(corner_arc((b, SLIT_END), (b, 0), (a, 0), TONGUE_R))
        arcs.append(corner_arc((b, 0), (a, 0), (a, SLIT_END), TONGUE_R))
        right = a
    arcs.append(channel(x0, right, c['end']))
    out = []
    for i, arc in enumerate(arcs):
        out.append(fp_line(fp, arcs[i - 1][2], arc[0], 'Edge.Cuts', 0.05, f'cut{i}'))
        out.append(fp_arc(fp, *arc, 'Edge.Cuts', 0.05, f'cut{i}'))
    return out


def edge_conn_a():
    fp = 'EdgeConn_FPC_16P_P3.0mm_A'
    body = []
    yc = FINGER_SETBACK + FINGER_L / 2
    for n, x in enumerate(CONTACTS_A, 1):
        body.append(pad_rect(fp, str(n), x, yc, FINGER_W, FINGER_L, n, layers=('F.Cu',)))
    body.append(fp_rect(fp, (-26, -0.75), (26, FINGER_ROOT - COVERLAY_LAP), 'F.Mask', 0, 'mask', fill=True))
    body.append(fp_rect(fp, (-26.5, -1.0), (26.5, 13.0), 'F.CrtYd', 0.05, 'crt'))
    body.append(fp_line(fp, (-25.5, 0), (25.5, 0), 'F.Fab', 0.1, 'edge'))
    body.append(fp_text(fp, '1', 24, 13.8, 'F.Fab', 'p1', 0.8, 0.12))
    body.append(fp_text(fp, '16', -24, 13.8, 'F.Fab', 'p16', 0.8, 0.12))
    body += flex_cutout(fp, '6158-9616', CONTACTS_A)
    body += plug_nose(fp, '6158-9616', 0)
    return fp, footprint(
        fp, 'Flexible circuit edge contacts, 16 positions (2x8 with keying '
        'gap), 3.0 mm pitch, 2.0 mm fingers; origin on tongue edge; matches '
        'Sumitomo MN-FPC 6158-9616',
        'FPC edge connector 3.0mm instrument cluster', body,
        attr=('smd', 'allow_soldermask_bridges'), ref_y=-2.0, val_y=15.0)


def edge_conn_b():
    fp = 'EdgeConn_FPC_10P_P3.0mm_B'
    body = []
    yc = FINGER_SETBACK + FINGER_L / 2
    for n, x in enumerate(CONTACTS_B, 1):
        body.append(pad_rect(fp, str(n), x, yc, FINGER_W, FINGER_L, n, layers=('F.Cu',)))
    body.append(fp_rect(fp, (-2.0, -0.75), (29.0, FINGER_ROOT - COVERLAY_LAP), 'F.Mask', 0, 'mask', fill=True))
    body.append(fp_rect(fp, (-2.5, -1.0), (29.5, 13.0), 'F.CrtYd', 0.05, 'crt'))
    body.append(fp_line(fp, (-1.5, 0), (28.5, 0), 'F.Fab', 0.1, 'edge'))
    body.append(fp_text(fp, '1', 27, 13.8, 'F.Fab', 'p1', 0.8, 0.12))
    body.append(fp_text(fp, '10', 0, 13.8, 'F.Fab', 'p10', 0.8, 0.12))
    body += flex_cutout(fp, '6158-8610', CONTACTS_B)
    body += plug_nose(fp, '6158-8610', 13.5)
    return fp, footprint(
        fp, 'Flexible circuit edge contacts, 10 positions, 3.0 mm pitch, '
        '2.0 mm fingers; origin on tongue edge at position 10; matches '
        'Sumitomo MN-FPC 6158-8610',
        'FPC edge connector 3.0mm instrument cluster', body,
        attr=('smd', 'allow_soldermask_bridges'), ref_y=-2.0, val_y=15.0)


# ---------------------------------------------------------------- terminals

def terminals(fp, descr, pts, d, r_out):  # noqa: D401
    body = []
    r_in = d / 2 + 0.25
    for i, (x, y) in enumerate(pts, 1):
        body.append(pad_npth(fp, x, y, d, i))
        body.append(ring_pad(fp, str(i), x, y, r_in, r_out, i))
        body.append(fp_circle(fp, (x, y), r_out, 'F.Mask', 0, f'mask{i}', fill=True))
        body.append(fp_circle(fp, (x, y), r_out + 0.5, 'F.CrtYd', 0.05, f'crt{i}'))
    return fp, footprint(fp, descr, 'terminal stud ring instrument cluster', body,
                         attr=('allow_soldermask_bridges',), ref_y=-6.0, val_y=6.0)


def gauge_terminals():
    return terminals('Terminal_Gauge_3x_D3.0mm_P10.0mm',
                     'Gauge stud terminals, 3 x 3.0 mm holes, 10.0 mm pitch, '
                     '8.0 mm contact rings; 1 IGN+, 2 GND, 3 sender',
                     [(-10, 0), (0, 0), (10, 0)], 3.0, 4.0)


def tach_terminals():
    return terminals('Terminal_Tach_3x_D4.5mm',
                     'Tachometer stud terminals, 3 x 4.5 mm holes, 8.0 mm '
                     'contact rings; 1 GND, 2 IGN-, 3 IGN+',
                     [(0, 0), (17.5, 32.5), (35.0, 15.0)], 4.5, 4.0)


def speed_terminals():
    return terminals('Terminal_Speed_2x_D3.0mm_P17.0mm',
                     'Speedometer terminals, 2 x 3.0 mm holes, 17.0 mm pitch, '
                     '5.6 mm contact rings',
                     [(-8.5, 0), (8.5, 0)], 3.0, 2.8)


def mounting_hole():
    fp = 'MountingHole_4.0mm_NPTH'
    body = [pad_npth(fp, 0, 0, 4.0, 1),
            fp_circle(fp, (0, 0), 2.5, 'F.CrtYd', 0.05, 'crt'),
            fp_circle(fp, (0, 0), 2.0, 'F.Fab', 0.1, 'fab')]
    return fp, footprint(fp, 'Mounting/locating hole, 4.0 mm, non-plated',
                         'mounting hole', body,
                         attr=('exclude_from_pos_files', 'exclude_from_bom'),
                         ref_y=-3.5, val_y=3.5)


def keepout_zone(fp, r, name):
    n = 48
    rc = r / math.cos(math.pi / n)
    pts = [['xy', r4(rc * math.cos(2 * math.pi * i / n)),
            r4(rc * math.sin(2 * math.pi * i / n))] for i in range(n)]
    return ['zone', ['net', 0], ['net_name', Q('')],
            ['layers', Q('F.Cu'), Q('B.Cu')], ['uuid', uid(fp, 'z', name)],
            ['name', Q(name)], ['hatch', 'edge', 0.5],
            ['connect_pads', ['clearance', 0]], ['min_thickness', 0.25],
            ['keepout', ['tracks', 'not_allowed'], ['vias', 'not_allowed'],
             ['pads', 'not_allowed'], ['copperpour', 'not_allowed'],
             ['footprints', 'allowed']],
            ['fill', ['thermal_gap', 0.5], ['thermal_bridge_width', 0.5]],
            ['polygon', ['pts'] + pts]]


def petal_contour(r, n, w, length, f):
    """Closed contour of a round hole with n radial slits, as line and arc
    pieces: slit ends fully round, petal corners filleted with radius f."""
    def pol(rad, a):
        return rad * math.cos(a), rad * math.sin(a)

    def off(along, across, a):
        c, s = math.cos(a), math.sin(a)
        return along * c - across * s, along * s + across * c
    tip = r + length
    h = w / 2 + f
    xc = math.sqrt((r + f) ** 2 - h * h)
    g = math.atan2(h, xc)
    mx, my = -math.cos(g), -math.sin(g) - 1
    q = math.hypot(mx, my) / f
    mx, my = mx / q, my / q
    out = []
    for i in range(n):
        a = math.pi / 2 + 2 * math.pi * i / n
        b = a + 2 * math.pi / n
        y = tip - w / 2
        c1, c2 = pol(r, a + g), pol(r, b - g)
        out += [(off(xc, -w / 2, a), off(y, -w / 2, a)),
                (off(y, -w / 2, a), pol(tip, a), off(y, w / 2, a)),
                (off(y, w / 2, a), off(xc, w / 2, a)),
                (off(xc, w / 2, a), off(xc + mx, h + my, a), c1),
                (c1, pol(r, (a + b) / 2), c2),
                (c2, off(xc + mx, -h - my, b), off(xc, -w / 2, b))]
    return out


def petal_hole(hole=3.7, n=6, w=0.3, length=1.0, f=0.2, clearance=0.3):
    post = design.MOUNT_POST_D
    fp = design.MOUNT_FP
    keep = hole / 2 + length + clearance
    body = []
    for i, p in enumerate(petal_contour(hole / 2, n, w, length, f)):
        draw = fp_line if len(p) == 2 else fp_arc
        body.append(draw(fp, *p, 'Edge.Cuts', 0.05, f'cut{i}'))
    body += [fp_circle(fp, (0, 0), keep, 'F.CrtYd', 0.05, 'crt'),
             fp_circle(fp, (0, 0), post / 2, 'F.Fab', 0.1, 'fab'),
             keepout_zone(fp, keep, 'post keep-out')]
    return fp, footprint(
        fp, f'Friction-lock hole for a {post} mm post: {hole} mm hole with {n} '
        f'radial slits, {w} x {length} mm, {f} mm petal corner fillets',
        'mounting hole petal friction', body,
        attr=('exclude_from_pos_files', 'exclude_from_bom'),
        ref_y=-4.2, val_y=4.2)


# ---------------------------------------------------------------- diode

def diode_axial():
    fp = 'D_DO-41_P15.24mm_Horizontal'
    p = 15.24
    body = []
    body.append(['pad', Q('1'), 'thru_hole', 'rect', ['at', 0, 0], ['size', 2.2, 2.2],
                 ['drill', 1.1], ['layers', Q('*.Cu'), Q('F.Mask')],
                 ['remove_unused_layers', 'no'], ['uuid', uid(fp, 'pad', 'th1')]])
    body.append(['pad', Q('2'), 'thru_hole', 'circle', ['at', p, 0], ['size', 2.2, 2.2],
                 ['drill', 1.1], ['layers', Q('*.Cu'), Q('F.Mask')],
                 ['remove_unused_layers', 'no'], ['uuid', uid(fp, 'pad', 'th2')]])
    c = p / 2
    bx0, bx1, by = c - 2.6, c + 2.6, 1.45
    body.append(fp_line(fp, (bx0, -by), (bx1, -by), 'F.SilkS', 0.15, 's1'))
    body.append(fp_line(fp, (bx0, by), (bx1, by), 'F.SilkS', 0.15, 's2'))
    body.append(fp_line(fp, (bx0, -by), (bx0, by), 'F.SilkS', 0.15, 's3'))
    body.append(fp_line(fp, (bx1, -by), (bx1, by), 'F.SilkS', 0.15, 's4'))
    body.append(fp_line(fp, (bx0 + 0.75, -by), (bx0 + 0.75, by), 'F.SilkS', 0.3, 'band'))
    body.append(fp_text(fp, 'K', -2.0, 0, 'F.SilkS', 'k', 1.0, 0.15))
    body.append(fp_rect(fp, (bx0, -1.35), (bx1, 1.35), 'F.Fab', 0.1, 'fab'))
    body.append(fp_line(fp, (bx0 + 0.75, -1.35), (bx0 + 0.75, 1.35), 'F.Fab', 0.3, 'fabband'))
    body.append(fp_line(fp, (0, 0), (bx0, 0), 'F.Fab', 0.1, 'lead1'))
    body.append(fp_line(fp, (bx1, 0), (p, 0), 'F.Fab', 0.1, 'lead2'))
    body.append(fp_rect(fp, (-1.35, -1.85), (p + 1.35, 1.85), 'F.CrtYd', 0.05, 'crt'))
    return fp, footprint(
        fp, 'Diode, DO-41 axial, 15.24 mm lead pitch; two 2 mm tracks pass '
        'between the leads under the body (1N4004-1N4007)',
        'diode DO-41 axial', body, attr=('through_hole',),
        ref_y=-2.6, val_y=2.6)


FOOTPRINTS = [bulb_mount, edge_conn_a, edge_conn_b, gauge_terminals,
              tach_terminals, speed_terminals, mounting_hole,
              petal_hole, diode_axial]


# ---------------------------------------------------------------- symbols

def sym_font(size=1.27):
    return ['effects', ['font', ['size', size, size]]]


def sym_prop(name, value, x, y, hide=False):
    n = ['property', Q(name), Q(value), ['at', x, y, 0], ['show_name', 'no'],
         ['do_not_autoplace', 'no']]
    if hide:
        n.append(['hide', 'yes'])
    n.append(sym_font())
    return n


def sym_pin(name, num, x, y, rot, length=2.54, etype='passive'):
    return ['pin', etype, 'line', ['at', x, y, rot], ['length', length],
            ['name', Q(name), sym_font()], ['number', Q(num), sym_font()]]


def symbol(name, ref, value, fp, descr, gfx, pins, keywords='',
           pin_names_hidden=False, pin_numbers_hidden=False, ref_xy=(0, 2.54),
           val_xy=(0, -2.54), on_board=True, in_bom=True):
    n = ['symbol', Q(name)]
    if pin_numbers_hidden:
        n.append(['pin_numbers', ['hide', 'yes']])
    pn = ['pin_names', ['offset', 1.016]]
    if pin_names_hidden:
        pn.append(['hide', 'yes'])
    n.append(pn)
    n += [['exclude_from_sim', 'yes'], ['in_bom', 'yes' if in_bom else 'no'],
          ['on_board', 'yes' if on_board else 'no'], ['in_pos_files', 'yes'],
          ['duplicate_pin_numbers_are_jumpers', 'no'],
          sym_prop('Reference', ref, *ref_xy), sym_prop('Value', value, *val_xy),
          sym_prop('Footprint', f'kancil-meter:{fp}' if fp else '', 0, 0, True),
          sym_prop('Datasheet', '', 0, 0, True),
          sym_prop('Description', descr, 0, 0, True)]
    if keywords:
        n.append(sym_prop('ki_keywords', keywords, 0, 0, True))
    n.append(['symbol', Q(f'{name}_0_1')] + gfx)
    n.append(['symbol', Q(f'{name}_1_1')] + pins)
    n.append(['embedded_fonts', 'no'])
    return n


def poly(pts, w=0.254, fill='none'):
    return ['polyline', ['pts'] + [['xy', x, y] for x, y in pts],
            ['stroke', ['width', w], ['type', 'default']], ['fill', ['type', fill]]]


def rect(x0, y0, x1, y1, fill='background'):
    return ['rectangle', ['start', x0, y0], ['end', x1, y1],
            ['stroke', ['width', 0.254], ['type', 'default']], ['fill', ['type', fill]]]


def circle(cx, cy, r, w=0.254):
    return ['circle', ['center', cx, cy], ['radius', r],
            ['stroke', ['width', w], ['type', 'default']], ['fill', ['type', 'none']]]


def box_symbol(name, ref, value, fp, descr, left, keywords, right=()):
    """left/right: lists of (number, name), top to bottom."""
    rows = max(len(left), len(right))
    hw = 7.62 if left and right else 5.08
    y0 = round((rows - 1) * 1.27, 2)
    top = round(y0 + 2.54, 2)
    gfx = [rect(-hw, top, hw, -top)]
    pl = []
    for side, pins in ((-1, left), (1, right)):
        for i, (num, nm) in enumerate(pins):
            pl.append(sym_pin(nm, str(num), side * (hw + 2.54), round(y0 - 2.54 * i, 2),
                              0 if side < 0 else 180))
    return symbol(name, ref, value, fp, descr, gfx, pl, keywords,
                  ref_xy=(0, top + 1.27), val_xy=(0, -top - 1.27))


def power_symbol(net, descr):
    n = ['symbol', Q(net), ['power', 'global'], ['pin_numbers', ['hide', 'yes']],
         ['pin_names', ['offset', 0], ['hide', 'yes']], ['exclude_from_sim', 'no'],
         ['in_bom', 'yes'], ['on_board', 'yes'], ['in_pos_files', 'yes'],
         ['duplicate_pin_numbers_are_jumpers', 'no'],
         sym_prop('Reference', '#PWR', 0, -3.81, True), sym_prop('Value', net, 0, 3.556),
         sym_prop('Footprint', '', 0, 0, True), sym_prop('Datasheet', '', 0, 0, True),
         sym_prop('Description', descr, 0, 0, True),
         sym_prop('ki_keywords', 'global power', 0, 0, True),
         ['symbol', Q(f'{net}_0_1'), poly([(-0.762, 1.27), (0, 2.54)], 0),
          poly([(0, 2.54), (0.762, 1.27)], 0), poly([(0, 0), (0, 2.54)], 0)],
         ['symbol', Q(f'{net}_1_1'),
          ['pin', 'power_in', 'line', ['at', 0, 0, 90], ['length', 0],
           ['name', Q(''), sym_font()], ['number', Q('1'), sym_font()]]],
         ['embedded_fonts', 'no']]
    return n


def symbols():
    out = []
    out.append(symbol(
        'Lamp', 'LA', 'Lamp', 'BulbMount_B8.5D_Twist',
        'Polarized indicator or illumination lamp in a twist-lock holder; '
        'pin 1 positive',
        [circle(0, 0, 2.54), poly([(-1.778, 1.778), (1.778, -1.778)]),
         poly([(-1.778, -1.778), (1.778, 1.778)]),
         poly([(-3.556, 0.762), (-3.556, 2.286)], 0.254),
         poly([(-4.318, 1.524), (-2.794, 1.524)], 0.254),
         poly([(2.794, 1.524), (4.318, 1.524)], 0.254)],
        [sym_pin('+', '1', -5.08, 0, 0), sym_pin('-', '2', 5.08, 0, 180)],
        'lamp bulb polarized', pin_names_hidden=True, pin_numbers_hidden=True,
        ref_xy=(0, 3.81), val_xy=(0, -3.81)))
    out.append(symbol(
        'D_Axial', 'D', '1N4007', 'D_DO-41_P15.24mm_Horizontal',
        'Rectifier diode, DO-41 axial (1N4004-1N4007)',
        [poly([(-1.27, 1.27), (-1.27, -1.27)]),
         poly([(1.27, 1.27), (1.27, -1.27), (-1.27, 0), (1.27, 1.27)]),
         poly([(1.27, 0), (-1.27, 0)], 0)],
        [sym_pin('K', '1', -3.81, 0, 0), sym_pin('A', '2', 3.81, 0, 180)],
        'diode rectifier', pin_names_hidden=True, pin_numbers_hidden=True))
    out.append(box_symbol(
        'Conn_FPC_A', 'J', 'Connector A', 'EdgeConn_FPC_16P_P3.0mm_A',
        'Cluster connector A, 16 flex edge contacts, 3.0 mm pitch',
        [], 'connector flex edge', right=[(i, f'A{i}') for i in range(1, 17)]))
    out.append(box_symbol(
        'Conn_FPC_B', 'J', 'Connector B', 'EdgeConn_FPC_10P_P3.0mm_B',
        'Cluster connector B, 10 flex edge contacts, 3.0 mm pitch',
        [], 'connector flex edge', right=[(i, f'B{i}') for i in range(1, 11)]))
    out.append(box_symbol(
        'Terminal_Gauge', 'J', 'Gauge', 'Terminal_Gauge_3x_D3.0mm_P10.0mm',
        'Gauge stud terminals: IGN+, GND, sender',
        [(3, 'SENDER'), (2, 'GND')], 'gauge terminal', right=[(1, 'IGN+')]))
    out.append(box_symbol(
        'Terminal_Tach', 'J', 'Tachometer', 'Terminal_Tach_3x_D4.5mm',
        'Tachometer stud terminals: GND, IGN-, IGN+',
        [(2, 'IGN-')], 'tachometer terminal', right=[(3, 'IGN+'), (1, 'GND')]))
    out.append(box_symbol(
        'Terminal_Speed', 'J', 'Speedometer', 'Terminal_Speed_2x_D3.0mm_P17.0mm',
        'Speedometer terminals', [(1, '1'), (2, '2')], 'speedometer terminal'))
    out.append(symbol(
        'MountingHole', 'H', 'MountingHole', design.MOUNT_FP,
        'Mounting or locating hole', [circle(0, 0, 1.27, 0.508)], [],
        'mounting hole', on_board=True, in_bom=False, ref_xy=(2.54, 0.635),
        val_xy=(2.54, -1.27)))
    out.append(power_symbol('IGN+', 'Power symbol creates a global label with name '
                            '"IGN+", ignition-switched battery supply'))
    return out


def write(path, node):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(sexp.dumps(node) + '\n')


def main():
    root = sys.argv[1]
    pretty = os.path.join(root, 'kancil-meter.pretty')
    os.makedirs(pretty, exist_ok=True)
    for f in FOOTPRINTS:
        name, node = f()
        write(os.path.join(pretty, name + '.kicad_mod'), node)
    lib = ['kicad_symbol_lib', ['version', SYM_VERSION],
           ['generator', Q('kancil-tools')]] + symbols()
    write(os.path.join(root, 'kancil-meter.kicad_sym'), lib)
    with open(os.path.join(root, 'fp-lib-table'), 'w') as f:
        f.write('(fp_lib_table\n\t(version 7)\n\t(lib (name "kancil-meter")'
                '(type "KiCad")(uri "${KIPRJMOD}/kancil-meter.pretty")'
                '(options "")(descr "VDO 73230E project footprints"))\n)\n')
    with open(os.path.join(root, 'sym-lib-table'), 'w') as f:
        f.write('(sym_lib_table\n\t(version 7)\n\t(lib (name "kancil-meter")'
                '(type "KiCad")(uri "${KIPRJMOD}/kancil-meter.kicad_sym")'
                '(options "")(descr "VDO 73230E project symbols"))\n)\n')


if __name__ == '__main__':
    main()
