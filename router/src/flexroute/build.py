"""The build: board and parameters in, routed board out."""
import contextlib
import dataclasses
import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import arcs, board, curves, place, search, write
from .config import RULES
from .fillets import corner_fillets
from .teardrops import teardrops

TRIES = 4      # routes finished at most, until one breaks no rule
STAGES = ('board', 'topology', 'placement', 'curves', 'layout')
SOURCES = {'topology': ('search', 'search_nb', 'refine', 'sleeves', 'graph', 'config'),
           'placement': ('place', 'portals', 'sleeves', 'graph', 'config'),
           'curves': ('curves', 'place', 'portals', 'sleeves', 'graph', 'config'),
           'layout': ('arcs', 'portals', 'sleeves', 'graph', 'config')}


def digest(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else json.dumps(p, sort_keys=True).encode())
        h.update(b'\0')
    return h.hexdigest()


def _code(stage):
    here = Path(__file__).parent
    return digest(*((here / f'{m}.py').read_bytes() for m in SOURCES[stage]))


def plain(o):
    """Through JSON, so a fresh result and a cached one are the same."""
    return json.loads(json.dumps(o))


class Build:
    def __init__(self, cfg, work, jobs=None, force=(), say=print):
        self.cfg, self.work, self.jobs, self.force, self.say = cfg, Path(work), jobs, set(force), say
        self.work.mkdir(parents=True, exist_ok=True)
        RULES.use(cfg.rules, cfg.nets)

    def _stage(self, name, key, make, suffix=''):
        """The saved result of a stage if it was made from the same inputs, else a new one."""
        f = self.work / f'{name}{suffix}.json'
        if name not in self.force and f.exists():
            old = json.loads(f.read_text())
            if old.get('key') == key:
                self.say(f'{name}: unchanged')
                return old['data']
        t = time.time()
        self.say(f'{name}: running')
        data = plain(make())
        f.write_text(json.dumps({'key': key, 'data': data}))
        self.say(f'{name}: {time.time() - t:.0f} s')
        return data

    def run(self):
        """(board, layout) of the cheapest route that breaks no rule, or else fewest"""
        cfg = self.cfg
        rules = [dataclasses.asdict(cfg.rules), cfg.nets]
        B = plain(board.read(cfg, self.work / 'board-raw.json', self.say))
        k = digest(B, rules, dataclasses.asdict(cfg.search), _code('topology'))
        routes = self._stage('topology', k, lambda: search.ranked(B, cfg.rules, cfg.search.seeds, cfg.search.rounds,
                                                                  self.jobs, self.say, cfg.nets))[:TRIES]
        done = [self.finish(B, routes[0][1], k)]
        if done[0]['violations'] and len(routes) > 1:
            self.say(f"the cheapest route breaks {len(done[0]['violations'])} rules; "
                     f'finishing the next {len(routes) - 1}, with logs in {self.work}')
            with ProcessPoolExecutor(min(len(routes) - 1, self.jobs or os.cpu_count() or 1)) as pool:
                done += pool.map(_finish, *zip(*[(cfg, self.work, self.force, B, T, k, f'-{i}')
                                                 for i, (_, T) in enumerate(routes[1:], 2)]))
        for i, ((cost, _), L) in enumerate(zip(routes, done), 1):
            self.say(f"route {i}: cost {cost / cfg.rules.scale:.1f}, {len(L['violations'])} violations")
        return B, min(done, key=lambda L: len(L['violations']))

    def finish(self, B, T, k, suffix=''):
        """The layout of topology T."""
        k = digest(k, T, _code('placement'))
        P = self._stage('placement', k, lambda: place.place(B, T), suffix)
        k = digest(k, _code('curves'))
        C = self._stage('curves', k, lambda: curves.smooth(B, T, P), suffix)
        k = digest(k, _code('layout'))
        return self._stage('layout', k, lambda: arcs.fit(B, T, C), suffix)

    def write(self, B, layout, out):
        drops, on_pad = teardrops(B, layout)
        text = write.render(self.cfg.board.read_text(), self.cfg.layer,
                            layout, drops, corner_fillets(B, layout), B['scale'])
        Path(out).write_text(text)
        self.say(f'{out}: {sum(len(b["els"]) for b in layout["bands"])} track pieces, {len(drops)} teardrops')


def _finish(cfg, work, force, B, T, k, suffix):
    with open(Path(work) / f'route{suffix}.log', 'w') as log, contextlib.redirect_stdout(log):
        return Build(cfg, work, force=force).finish(B, T, k, suffix)
