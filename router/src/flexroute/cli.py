"""flexroute build CONFIG.toml: route a KiCad board from a parameter file."""
import argparse
import dataclasses
import json
import sys
from pathlib import Path

from . import build, check, config
from .board import BoardError
from .search import SearchError
from .write import WriteError


def main(argv=None):
    ap = argparse.ArgumentParser(prog='flexroute', description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='route the board and check it')
    b.add_argument('config')
    b.add_argument('-o', '--out', help='board to write (default: the board itself)')
    b.add_argument('-w', '--work', help='folder for stage results (default: routing/ beside CONFIG)')
    b.add_argument('-j', '--jobs', type=int, help='parallel searches')
    b.add_argument('--force', action='append', default=[], choices=build.STAGES[1:], help='run this stage again')
    b.add_argument('--no-check', action='store_true')
    c = sub.add_parser('check', help="run KiCad's design rule check")
    c.add_argument('config')
    p = sub.add_parser('params', help='list every rule with its default, or its value in CONFIG')
    p.add_argument('config', nargs='?')
    a = ap.parse_args(argv)
    try:
        return {'build': _build, 'check': _check, 'params': _params}[a.cmd](a)
    except (config.ConfigError, BoardError, SearchError, WriteError, OSError) as e:
        print(f'flexroute: {e}', file=sys.stderr)
        return 2


def _params(a):
    cfg = config.load(a.config) if a.config else None
    rules = cfg.rules if cfg else None
    for f in dataclasses.fields(config.Rules):
        m = f.metadata
        if rules:
            v = f'{getattr(rules, f.name):g}'
        elif f.name in ('width', 'clearance'):
            v = 'required'
        elif m.get('same_as'):
            v = m['same_as']
        else:
            v = f"{m['widths']} x width" if m.get('widths') else f'{f.default:g}'
        print(f'{f.name:24}{v:<14}{m["doc"]}{", mm" if m["length"] else ""}')
    for net, v in (cfg.nets if cfg else {}).items():
        print(f'{f"nets.{net}.clearance":24}{v:<14g}copper to other nets, mm')
    return 0


def _build(a):
    cfg = config.load(a.config)
    run = build.Build(cfg, a.work or cfg.path.parent / 'routing', a.jobs, a.force, lambda *m: print(*m, flush=True))
    B, layout = run.run()
    out = Path(a.out) if a.out else cfg.board
    run.write(B, layout, out)
    bad = len(layout['violations'])
    print(f'{bad} rule violations left by the router')
    for v in layout['violations'][:20]:
        print('  ', _violation(v, B['scale']))
    return (0 if a.no_check else _report(out)) or (1 if bad else 0)


def _violation(v, scale):
    """One line for a violation, in millimetres."""
    kind, net, other, value, at = v[:5]
    x, y = (c / scale for c in json.loads(at))
    size = f'{float(value):.1f} degrees' if kind == 'edge connector exit' else f'{float(value) / scale:.3f} mm'
    beside = f' and {other}' if kind.startswith('track to') and other != 'None' else ''
    return f'{kind}: {net}{beside}, {size} at ({x:.1f}, {y:.1f})'


def _check(a):
    return _report(config.load(a.config).board)


def _report(path):
    r = check.drc(path, parity=path.with_suffix('.kicad_sch').exists())
    print(f"KiCad DRC: {sum(r['violations'].values())} violations {dict(r['violations'])}, "
          f"{r['unconnected']} unconnected, {r['parity']} schematic differences")
    return 1 if r['violations'] or r['unconnected'] or r['parity'] else 0


if __name__ == '__main__':
    sys.exit(main())
