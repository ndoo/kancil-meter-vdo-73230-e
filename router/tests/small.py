"""A 50 x 30 mm board with 0.5 mm tracks: two rows of pads, a slot and two holes."""
import math

from flexroute.config import Config, Parts, Rules, Search

RULES = {'width': 0.5, 'neck_floor': 0.3, 'width_min': 0.2, 'width_step': 0.05, 'clearance': 0.2,
         'clearance_reduced': 0.15, 'pad_clearance_reduced': 0.15, 'relief_clearance': 0.5, 'relief_radius': 0.6,
         'neck_gap': 2.5, 'neck_group_gap': 0.25, 'bend_radius': 5.0, 'exit_lead': 0.25, 'exit_radius': 0.5,
         'bundle_reach': 1.0, 'bundle_min': 2.5, 'teardrop_length': 0.75, 'fillet_max': 0.75, 'fillet_min': 0.125}


def circle(x, y, r, n=32):
    return [[x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n)] for i in range(n)]


def pad(ref, num, net, x, y, r=0.8):
    return {'ref': ref, 'num': num, 'net': net, 'pos': [x, y], 'npth': False, 'size': [2 * r, 2 * r],
            'angle': 0.0, 'poly': [circle(x, y, r)]}


def lines(ring):
    return [{'type': 'line', 'a': a, 'b': b, 'ref': None} for a, b in zip(ring, ring[1:] + ring[:1])]


def cutout(x, y, top, bottom):
    """An opening with a contact above and one below it."""
    def contact(num, net, mid):
        a = [math.radians(mid - 87 + 6 * i) for i in range(30)]
        ring = [[x + r * math.cos(q), y + r * math.sin(q)] for r, s in ((2.0, a), (2.8, a[::-1])) for q in s]
        return {'ref': 'L', 'num': num, 'net': net, 'pos': [x, y + (2.4 if mid > 0 else -2.4)], 'npth': False,
                'size': [5.6, 0.8], 'angle': 0.0, 'poly': [ring]}
    return [contact('1', top, -90), contact('2', bottom, 90)], circle(x, y, 1.9)


def raw(k=1.0, with_cutout=False):
    """The board in millimetres, k times its size."""
    ext = [[0.0, 0.0], [50.0, 0.0], [50.0, 30.0], [0.0, 30.0]]
    slot = [[22.0, 8.0], [28.0, 8.0], [28.0, 21.0], [22.0, 21.0]]
    pads = [pad('A', str(i + 1), f'N{i + 1}', 5.0, 5.0 + 4 * i) for i in range(5)]
    pads += [pad('B', str(i + 1), f'N{i + 1}', 45.0, 5.0 + 4 * i) for i in range(5)]
    pads.append(pad('C', '1', 'N1', 35.0, 3.0))
    pads.append({'ref': 'H1', 'num': '', 'net': '', 'pos': [15.0, 26.0], 'npth': True, 'size': [2.0, 2.0],
                 'angle': 0.0, 'drill': 2.0})
    hole = {'type': 'circle', 'c': [15.0, 26.0], 'r': 1.0, 'ref': 'H1'}
    B = {'pads': pads, 'outline': [[ext, slot, circle(15.0, 26.0, 1.0)]], 'edges': lines(ext) + lines(slot) + [hole],
         'footprints': [{'ref': r, 'pos': [0.0, 0.0], 'rot': 0.0, 'fpid': 'lib:' + r} for r in ('A', 'B', 'C', 'H1')]}
    if with_cutout:      # both contacts are easiest to reach from the left
        contacts, opening = cutout(37.0, 15.0, 'N2', 'N4')
        B['pads'] = [p for p in B['pads'] if (p['ref'], p['net']) not in (('B', 'N2'), ('B', 'N4'))] + contacts
        B['outline'][0].append(opening)
        B['edges'].append({'type': 'circle', 'c': [37.0, 15.0], 'r': 1.9, 'ref': 'L'})
        B['footprints'].append({'ref': 'L', 'pos': [37.0, 15.0], 'rot': 0.0, 'fpid': 'lib:L'})
    return grow(B, k)


def grow(o, k, key=None):
    if isinstance(o, dict):
        return {n: grow(v, k, n) for n, v in o.items()}
    if isinstance(o, list):
        return [grow(v, k, key) for v in o]
    return o * k if isinstance(o, float) and key not in ('rot', 'angle') else o


def config(k=1.0):
    return Config(board=None, rules=Rules(**{n: v * k for n, v in RULES.items()}), parts=Parts(),
                  search=Search(seeds=2, rounds=30))
