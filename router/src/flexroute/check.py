"""KiCad's design rule check on a routed board."""
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from .board import BoardError, kicad_cli


def drc(path, parity=True):
    """{'violations': Counter, 'unconnected': n, 'parity': n}"""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / 'drc.json'
        p = subprocess.run([kicad_cli(), 'pcb', 'drc', '--severity-all', *(['--schematic-parity'] if parity else []),
                            '--format', 'json', '-o', str(out), str(path)], capture_output=True, text=True)
        if not out.exists():
            raise BoardError(f'KiCad could not check {path}:\n{(p.stderr or p.stdout).strip()[-2000:]}')
        j = json.loads(out.read_text())
    return {'violations': Counter(v['type'] for v in j['violations']), 'unconnected': len(j['unconnected_items']),
            'parity': len(j.get('schematic_parity', []))}
