"""Rules and part roles of one board, read from a TOML file.

The solver works in units where a full-width track is SOLVER_WIDTH wide.
`Rules.scale` converts millimetres to those units; every length property here
is already converted, so solver modules never see millimetres.
"""
import dataclasses
import fnmatch
import math
import tomllib
from pathlib import Path

SOLVER_WIDTH = 2.0


class ConfigError(ValueError):
    pass


def _mm(doc, default=None, widths=None, same_as=None, low=0.0):
    """A length. Without a value it is a multiple of the track width, or equal to another rule."""
    return dataclasses.field(default=default, metadata={'length': True, 'doc': doc, 'low': low,
                                                        'widths': widths, 'same_as': same_as})


def _num(doc, default, low=0.0):
    return dataclasses.field(default=default, metadata={'length': False, 'doc': doc, 'low': low})


@dataclasses.dataclass
class Rules:
    width: float = _mm('full track width', 0.5, low=0.01)
    clearance: float = _mm('copper to other nets, holes and board edges', 0.2, low=0.001)
    neck_floor: float = _mm('narrowest neck before clearances are reduced', widths=0.5, low=0.01)
    width_min: float = _mm('narrowest neck allowed at all', same_as='neck_floor', low=0.01)
    width_step: float = _mm('step between neck widths', widths=0.05, low=0.001)
    clearance_reduced: float = _mm('track to track where a neck alone does not fit', same_as='clearance', low=0.001)
    pad_clearance_reduced: float = _mm('track to pad where a neck alone does not fit', same_as='clearance', low=0.001)
    relief_clearance: float = _mm('extra clearance from slit ends and mounting holes', 0.0)
    relief_radius: float = _mm('inside arcs of the outline up to this radius are slit ends', widths=0.5)
    neck_gap: float = _mm('shortest stretch a track widens to between two necks', widths=5)
    neck_group_gap: float = _mm('necks closer than this share one width', widths=0.5)
    bend_radius: float = _mm('radius bends are opened towards', widths=10, low=0.01)
    exit_lead: float = _mm('straight run out of an edge-connector contact', widths=0.5)
    exit_radius: float = _mm('first bend after that run', widths=1)
    bundle_reach: float = _mm('tracks further apart than this are not pulled together', widths=2)
    bundle_min: float = _mm('shortest side-by-side run worth pulling together', widths=5)
    bundle_angle: float = _num('largest angle between bundled tracks, degrees', 30.0)
    bundle_weight: float = _num('track length worth spending per length bundled, below 1', 0.33)
    turn_weight: float = _mm('track length worth spending to save one radian of bends', widths=4.5)
    teardrop_length: float = _mm('length of the teardrop at a width change', widths=1.5)
    fillet_max: float = _mm('largest fillet at forks and pads', widths=1.5)
    fillet_min: float = _mm('smallest fillet worth drawing', widths=0.25, low=0.001)

    def __post_init__(self):
        for f in dataclasses.fields(self):
            v = getattr(self, f.name)
            if v is None and f.metadata['same_as']:
                v = getattr(self, f.metadata['same_as'])
            elif v is None:
                v = round(f.metadata['widths'] * self.width, 6)
            setattr(self, f.name, v)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ConfigError(f'rules.{f.name}: expected a number, got {v!r}')
            if v < f.metadata['low']:
                raise ConfigError(f'rules.{f.name}: {v} is below {f.metadata["low"]}')
        if self.bundle_weight >= 1:
            raise ConfigError(f'rules.bundle_weight: {self.bundle_weight} is not below 1')
        for a, b in (('width_min', 'neck_floor'), ('neck_floor', 'width'),
                     ('clearance_reduced', 'clearance'), ('pad_clearance_reduced', 'clearance'),
                     ('fillet_min', 'fillet_max')):
            if getattr(self, a) > getattr(self, b):
                raise ConfigError(f'rules.{a} is larger than rules.{b}')

    @property
    def scale(self):
        return SOLVER_WIDTH / self.width

    def solver(self):
        """The same rules in solver units."""
        k = self.scale
        return SolverRules(**{f.name: getattr(self, f.name) * (k if f.metadata['length'] else 1)
                              for f in dataclasses.fields(self)})


class SolverRules(Rules):
    @property
    def widths(self):
        n = int((self.width - self.width_min) / self.width_step + 1e-6)
        return [round(self.width - self.width_step * i, 6) for i in range(n + 1)]

    @property
    def fits(self):
        """(width, clearance) choices of a bottleneck, best first."""
        return [(w, self.clearance) for w in self.widths if w >= self.neck_floor - 1e-9] + \
            [(self.neck_floor, self.clearance_reduced)]


@dataclasses.dataclass
class Parts:
    """Footprints with a role in the routing, by reference or footprint name (globs).

    edge_connectors: contacts that tracks leave straight along their axis
    cutouts: contacts around an opening in the board, such as a bulb holder's
    holes: treated as a plain hole of the given diameter
    """
    edge_connectors: list = dataclasses.field(default_factory=list)
    cutouts: list = dataclasses.field(default_factory=list)
    holes: dict = dataclasses.field(default_factory=dict)

    def role(self, ref, footprint):
        name = footprint.split(':')[-1]
        for role, pats in (('edge_connector', self.edge_connectors), ('cutout', self.cutouts)):
            if any(fnmatch.fnmatchcase(ref, p) or fnmatch.fnmatchcase(name, p) for p in pats):
                return role
        return None

    def hole_diameter(self, ref, footprint):
        name = footprint.split(':')[-1]
        return next((d for p, d in self.holes.items()
                     if fnmatch.fnmatchcase(ref, p) or fnmatch.fnmatchcase(name, p)), None)


@dataclasses.dataclass
class Search:
    seeds: int = 24
    rounds: int = 40


@dataclasses.dataclass
class Config:
    board: Path
    layer: str = 'F.Cu'
    rules: Rules = dataclasses.field(default_factory=Rules)
    parts: Parts = dataclasses.field(default_factory=Parts)
    search: Search = dataclasses.field(default_factory=Search)
    nets: dict = dataclasses.field(default_factory=dict)      # net name or glob -> clearance
    path: Path = None


def _section(cls, name, data):
    known = {f.name for f in dataclasses.fields(cls)}
    for k in data:
        if k not in known:
            raise ConfigError(f'{name}.{k}: unknown setting; known: {", ".join(sorted(known))}')
    return cls(**data)


def _nets(data, rules):
    """{net name or glob: clearance} from the [nets] tables."""
    out = {}
    for name, table in data.items():
        if not isinstance(table, dict) or set(table) != {'clearance'}:
            raise ConfigError(f'nets.{name}: give it a clearance, and nothing else')
        v = table['clearance']
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ConfigError(f'nets.{name}.clearance: expected a number, got {v!r}')
        if v < rules.clearance:
            raise ConfigError(f'nets.{name}.clearance: {v} is below rules.clearance')
        out[name] = v
    return out


def load(path):
    path = Path(path)
    data = tomllib.loads(path.read_text())
    top = {'board', 'layer', 'rules', 'parts', 'search', 'nets'}
    for k in data:
        if k not in top:
            raise ConfigError(f'{k}: unknown setting; known: {", ".join(sorted(top))}')
    if 'board' not in data:
        raise ConfigError('board: missing, the .kicad_pcb file to route')
    rules = _section(Rules, 'rules', data.get('rules', {}))
    for k in ('width', 'clearance'):
        if k not in data.get('rules', {}):
            raise ConfigError(f'rules.{k}: missing, give it in millimetres')
    return Config(board=(path.parent / data['board']).resolve(), layer=data.get('layer', 'F.Cu'),
                  rules=rules,
                  parts=_section(Parts, 'parts', data.get('parts', {})),
                  search=_section(Search, 'search', data.get('search', {})),
                  nets=_nets(data.get('nets', {}), rules), path=path.resolve())


class _Active:
    """The solver rules in force; set once per process with use()."""

    def __init__(self):
        self.use(Rules())

    def use(self, rules, nets=None):
        r = rules.solver()
        for f in dataclasses.fields(r):
            setattr(self, f.name, getattr(r, f.name))
        self.widths, self.fits = r.widths, r.fits
        self._nets = {n: v * rules.scale - r.clearance for n, v in (nets or {}).items()}
        self._own = {}
        self.extra_max = max(self._nets.values(), default=0.0)

    def own_extra(self, net):
        """What a net asks for beyond the clearance between any two nets."""
        if net not in self._own:
            self._own[net] = max((v for p, v in self._nets.items()
                                  if net == p or fnmatch.fnmatchcase(net, p)), default=0.0)
        return self._own[net]

    def extra(self, a, b):
        """Clearance between nets a and b beyond that between any two nets."""
        return 0.0 if a == b else max(self.own_extra(a), self.own_extra(b))


RULES = _Active()
