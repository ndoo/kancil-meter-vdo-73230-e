"""Write tracks, teardrops and fillets into a .kicad_pcb as text.

Everything else in the file stays byte for byte as it was, and the same
layout always gives the same file: item ids are derived from their content.
"""
import re
import uuid

from .teardrops import points

OWN = 'f1e7c0de-0000-5'          # start of the ids of polygons this program wrote
TEARDROP_PRIORITY = 30000        # KiCad's own for teardrops
BLOCK = r'^\t\({}\n(?:(?!^\t\)\n).*\n)*?^\t\)\n'


class WriteError(ValueError):
    pass


def num(v):
    s = f'{v:.6f}'.rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def _id(*parts):
    h = uuid.uuid5(uuid.NAMESPACE_URL, 'flexroute:' + '|'.join(parts)).hex
    return f'{OWN}{h[:3]}-{"89ab"[int(h[3], 16) % 4]}{h[4:7]}-{h[7:19]}'


def _net_writer(text):
    """KiCad 10 names the net; older files refer to a numbered table."""
    table = {n: i for i, n in re.findall(r'^\t\(net (\d+) "((?:[^"\\]|\\.)*)"\)$', text, re.M)}
    if not table:
        return lambda net, zone=False: f'\t\t(net "{net}")\n'

    def ref(net, zone=False):
        if net not in table:
            raise WriteError(f'net {net} is not in the board')
        return f'\t\t(net {table[net]})\n' + (f'\t\t(net_name "{net}")\n' if zone else '')
    return ref


def clear(text, layer):
    """The board without tracks, teardrops and earlier fillets on layer."""
    on = f'(layer "{layer}")'
    for kind in ('segment', 'arc'):
        text = re.sub(BLOCK.format(kind), lambda m: '' if on in m[0] else m[0], text, flags=re.M)
    text = re.sub(BLOCK.format('zone'), lambda m: '' if '(teardrop' in m[0] and on in m[0] else m[0], text, flags=re.M)
    return re.sub(BLOCK.format('gr_poly'), lambda m: '' if f'(uuid "{OWN}' in m[0] else m[0], text, flags=re.M)


def _xy(p):
    return f'{num(p[0])} {num(p[1])}'


def _pts(poly, tabs):
    return ''.join(f'{tabs}(xy {_xy(p)})\n' for p in poly)


def render(text, layer, layout, drops, fillets, scale):
    """The board text with the layout's copper; coordinates are divided by scale."""
    net_of, seen, out = _net_writer(text), {}, []

    def item(body, *key):
        n = seen[key] = seen.get(key, -1) + 1
        return body.replace('@ID@', _id(*key, str(n)))
    un = lambda p: (p[0] / scale, p[1] / scale)
    for b in layout['bands']:
        last = None
        for e, w in zip(b['els'], b['w']):
            p, m, q = (x and un(x) for x in points(e))
            start = last or _xy(p)
            last = _xy(q)
            mid = f'\t\t(mid {_xy(m)})\n' if m else ''
            kind = 'arc' if m else 'segment'
            body = (f'\t({kind}\n\t\t(start {start})\n{mid}\t\t(end {last})\n\t\t(width {num(w / scale)})\n'
                    f'\t\t(layer "{layer}")\n{net_of(b["net"])}\t\t(uuid "@ID@")\n\t)\n')
            out.append(item(body, kind, b['net'], start, mid, last))
    for net, poly in fillets:
        pts = [un(p) for p in poly]
        out.append(item(f'\t(gr_poly\n\t\t(pts\n{_pts(pts, chr(9) * 3)}\t\t)\n'
                        f'\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type solid)\n'
                        f'\t\t)\n\t\t(fill yes)\n\t\t(layer "{layer}")\n{net_of(net)}\t\t(uuid "@ID@")\n\t)\n',
                        'fillet', net, _xy(pts[0])))
    for i, (net, poly) in enumerate(drops):
        pts = [un(p) for p in poly]
        out.append(item(
            f'\t(zone\n{net_of(net, True)}\t\t(layer "{layer}")\n\t\t(uuid "@ID@")\n\t\t(hatch none 0.1)\n'
            f'\t\t(priority {TEARDROP_PRIORITY + i})\n'
            f'\t\t(attr\n\t\t\t(teardrop\n\t\t\t\t(type track_end)\n\t\t\t)\n\t\t)\n'
            f'\t\t(connect_pads yes\n\t\t\t(clearance 0)\n\t\t)\n\t\t(min_thickness 0.0254)\n'
            f'\t\t(fill yes\n'
            f'\t\t\t(thermal_gap 0.5)\n\t\t\t(thermal_bridge_width 0.5)\n\t\t\t(island_removal_mode 1)\n\t\t)\n'
            f'\t\t(polygon\n\t\t\t(pts\n{_pts(pts, chr(9) * 4)}\t\t\t)\n\t\t)\n'
            f'\t\t(filled_polygon\n\t\t\t(layer "{layer}")\n\t\t\t(pts\n{_pts(pts, chr(9) * 4)}\t\t\t)\n\t\t)\n\t)\n',
            'teardrop', net, _xy(pts[0])))
    base = clear(text, layer)
    at = [m.start() for m in re.finditer(r'^(?:\t\(embedded_fonts|\)\s*$)', base, re.M)]
    if not at:
        raise WriteError('not a KiCad board file')
    return base[:at[0]] + ''.join(out) + base[at[0]:]
