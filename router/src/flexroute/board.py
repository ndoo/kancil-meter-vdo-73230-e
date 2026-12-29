"""Router input from a KiCad board: part roles, fixed order, solver units."""
import fnmatch
import json
import math
import os
import platform
import shutil
import subprocess
from pathlib import Path

from .config import Parts

PAD_ERROR = 0.0025     # of a track width, how closely polygons follow the curves of pads
MAC = Path('/Applications/KiCad/KiCad.app/Contents')


class BoardError(ValueError):
    pass


def kicad_python():
    """KiCad's Python: $FLEXROUTE_KICAD_PYTHON, the macOS app's, or the system's."""
    env = os.environ.get('FLEXROUTE_KICAD_PYTHON')
    if env:
        return env
    mac = MAC / 'Frameworks/Python.framework/Versions/Current/bin/python3'
    if platform.system() == 'Darwin' and mac.exists():
        return str(mac)
    return shutil.which('python3', path='/usr/bin') or 'python3'


def kicad_cli():
    env = os.environ.get('FLEXROUTE_KICAD_CLI')
    if env:
        return env
    return shutil.which('kicad-cli') or str(MAC / 'MacOS/kicad-cli')


def read(cfg, raw_path, say=lambda line: None):
    script = Path(__file__).with_name('kicad_read.py')
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME', 'VIRTUAL_ENV')}
    p = subprocess.run([kicad_python(), str(script), str(cfg.board), cfg.layer, str(cfg.rules.width * PAD_ERROR),
                        str(raw_path)],
                       capture_output=True, text=True, env=env)
    if p.returncode:
        raise BoardError(f'KiCad could not read {cfg.board}:\n{p.stderr.strip()[-2000:]}')
    raw = json.loads(Path(raw_path).read_text())
    unsupported(raw.get('ignored', {}))
    if raw.get('drawn'):
        say(f"note: {raw['drawn']} drawings or texts on {cfg.layer} are not routed around; "
            "KiCad's check finds any that a track touches")
    for line in stricter(raw.get('limits', {}), cfg.rules):
        say(line)
    return prepare(raw, cfg)


def unsupported(ignored):
    """Refuse a board holding copper the router would route through or remove."""
    found = [f'{n} {what}' for what, n in ignored.items() if n]
    if found:
        raise BoardError(f"the board holds {', '.join(found)}, which are not supported; remove or unlock them first")


def stricter(limits, rules):
    """A line for each limit of KiCad's board setup that the rules would break."""
    own = {'track width': ('width_min', rules.width_min)}
    return [f"note: KiCad's board setup asks for {v:g} mm {what}, but rules.{k} is {have:g}; its check may fail"
            for what, v in limits.items() for k, have in [own.get(what, ('clearance', rules.clearance))]
            if have < v - 1e-9]


def _ring(r):
    k = min(range(len(r)), key=lambda i: r[i])
    return r[k:] + r[:k]


def _centre(r):
    return [(min(q[k] for q in r) + max(q[k] for q in r)) / 2 for k in (0, 1)]


def slot_edges(p):
    """A slotted hole as a ring and as outline lines and arcs."""
    (ax, ay), (bx, by) = p['slot']
    r, t = p['drill'] / 2, math.atan2(by - ay, bx - ax)
    at = lambda c, a: [c[0] + r * math.cos(a), c[1] + r * math.sin(a)]
    ring, edges = [], []
    for c, t0 in (((bx, by), t - math.pi / 2), ((ax, ay), t + math.pi / 2)):
        ring += [at(c, t0 + math.pi * i / 32) for i in range(33)]
        edges.append({'type': 'arc', 'c': list(c), 'r': r, 'a': at(c, t0), 'm': at(c, t0 + math.pi / 2),
                      'b': at(c, t0 + math.pi), 'ref': p['ref']})
    ends = [e[k] for e in edges for k in 'ab']
    return ring, edges + [{'type': 'line', 'a': ends[i], 'b': ends[(i + 1) % 4], 'ref': p['ref']} for i in (1, 3)]


def prepare(raw, cfg):
    """Raw board (mm) to solver input. The order of items in the file has no effect."""
    if len(raw['outline']) != 1:
        raise BoardError(f"the board has {len(raw['outline'])} outlines; one is supported")
    fpid = {f['ref']: f['fpid'] for f in raw['footprints']}
    as_holes, centres, pads = set(), [], []
    for f in raw['footprints']:
        d = cfg.parts.hole_diameter(f['ref'], f['fpid'])
        if d:
            as_holes.add(f['ref'])
            centres.append(f['pos'])
            pads.append({'ref': f['ref'], 'num': '', 'net': '', 'pos': f['pos'], 'npth': True,
                         'size': [d, d], 'angle': 0.0, 'drill': d, 'role': None})
    slots, slot_lines = [], []
    for p in raw['pads']:
        if p['ref'] in as_holes:
            continue
        if p['npth'] and p.get('slot'):
            ring, lines = slot_edges(p)
            slots.append(ring)
            slot_lines += lines
        else:
            pads.append({**p, 'role': cfg.parts.role(p['ref'], fpid[p['ref']])})
    near = lambda r: any(max(abs(a - b) for a, b in zip(_centre(r), p)) < 0.05 for p in centres)
    ext, *holes = raw['outline'][0]
    B = {'pads': sorted(pads, key=lambda p: (p['ref'], p['num'], p['pos'])),
         'footprints': sorted(({**f, 'role': cfg.parts.role(f['ref'], f['fpid'])} for f in raw['footprints']),
                              key=lambda f: (f['ref'], f['pos'])),
         'outline': [[_ring(ext)] + sorted(_ring(h) for h in [h for h in holes if not near(h)] + slots)],
         'edges': sorted([e for e in raw['edges'] if e['ref'] not in as_holes] + slot_lines,
                         key=lambda e: json.dumps(e, sort_keys=True))}
    for pat in cfg.parts.holes:
        if not any(Parts(holes={pat: 1}).hole_diameter(f['ref'], f['fpid']) for f in raw['footprints']):
            raise BoardError(f'parts.holes: {pat} matches no footprint')
    seen = {}
    for p in B['pads']:        # pads that share a number are told apart by a suffix
        if not p['npth']:
            k = seen[p['ref'], p['num']] = seen.get((p['ref'], p['num']), 0) + 1
            if k > 1:
                p['num'] += f'~{k}'
    for role in ('edge_connector', 'cutout'):
        pats = getattr(cfg.parts, role + 's')
        if pats and not any(f['role'] == role for f in B['footprints']):
            raise BoardError(f'parts.{role}s = {pats} matches no footprint')
    nets = {p['net'] for p in B['pads']}
    for name in cfg.nets:
        if not any(n == name or fnmatch.fnmatchcase(n, name) for n in nets):
            raise BoardError(f'nets.{name} matches no net')
    return scaled(B, cfg.rules.scale)


def scaled(B, k):
    pt = lambda q: [q[0] * k, q[1] * k]
    out = {'scale': k, 'pads': [], 'footprints': [{**f, 'pos': pt(f['pos'])} for f in B['footprints']],
           'outline': [[[pt(q) for q in r] for r in o] for o in B['outline']], 'edges': []}
    for p in B['pads']:
        q = {**p, 'pos': pt(p['pos']), 'size': pt(p['size'])}
        if 'poly' in p:
            q['poly'] = [[pt(v) for v in r] for r in p['poly']]
        if 'drill' in p:
            q['drill'] = p['drill'] * k
        out['pads'].append(q)
    for e in B['edges']:
        q = {n: pt(v) if isinstance(v, list) else v for n, v in e.items()}
        if 'r' in e:
            q['r'] = e['r'] * k
        out['edges'].append(q)
    return out
