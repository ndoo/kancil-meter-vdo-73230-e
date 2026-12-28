import math
import random

import numpy as np
import pytest
import small
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

from flexroute import arcs, board, curves, place, refine, search
from flexroute.build import plain
from flexroute.config import RULES
from flexroute.portals import Portals
from flexroute.fillets import corner_fillets, line
from flexroute.sleeves import exact_outline, pad_extra
from flexroute.teardrops import teardrops


@pytest.fixture(scope='module')
def routed():
    cfg = small.config()
    RULES.use(cfg.rules)
    B = plain(board.prepare(small.raw(), cfg))
    found = [r for r in (search.search(B, s, 30) for s in range(3)) if r]
    assert found
    T = plain(min(found, key=lambda r: r[1])[0])
    return B, plain(arcs.fit(B, T, plain(curves.smooth(B, T, plain(place.place(B, T)))))), T


def test_placement_starts_from_the_topology_s_order():
    cfg = small.config()
    RULES.use(cfg.rules)
    B = plain(board.prepare(small.raw(), cfg))
    n = next(n for n in (search.Negotiation(B, s) for s in range(3)) if n.negotiate(30))
    po = Portals(B, plain(n.topology()))
    for k, order in enumerate(n.sk.order):
        there = [po.bands[bi]['net'] for _, bi in po.sleeves.on_edge.get(k, [])]
        here = [n.sk.xs[x][1] for x in order]
        # N1 forks, and a fork may touch an edge without crossing it
        assert [m for m in there if m != 'N1'] == [m for m in here if m != 'N1']


def test_tracks_keep_their_order_around_a_corner(routed):
    """Also where they run in opposite directions."""
    B, T = routed[0], plain(routed[2])
    mesh = search.Sketch(B).mesh
    for i, k in enumerate(T['edge']):      # crowd each edge's tracks to one of its ends, in the same order
        if k >= 0:
            p, q = (mesh.P[v] for v in mesh.edges[k])
            u = np.linalg.norm(T['xy'][i] - p) / np.linalg.norm(q - p)
            u = u ** 3 if k % 2 else 1 - (1 - u) ** 3
            T['xy'][i] = (p + u * (q - p)).tolist()
    for flip in range(4):
        # reversing a net's nodes reverses the direction its track is read in
        n = len(T['xy'])
        perm = sorted(range(n), key=lambda i: (T['net'][i], i if (T['net'][i] >> flip) & 1 else -i))
        at = {i: q for q, i in enumerate(perm)}
        U = {**T, **{k: [T[k][i] for i in perm] for k in ('xy', 'net', 'term', 'edge')},
             'edges': [[at[i], at[j]] for i, j in T['edges']]}
        po = Portals(B, U)
        for (v, ka, kb), rays in po.rays.items():
            for k in (ka, kb):
                x = [bi for _, bi in po.sleeves.on_edge.get(k, [])]
                x = x if po.E[k][0] == v else x[::-1]
                for _, P in rays:
                    if all(bi in x for bi in P.tracks):
                        assert P.tracks == [bi for bi in x if bi in P.tracks]


def copper(layout):
    out = {}
    for b in layout['bands']:
        out.setdefault(b['net'], []).extend(line(e).buffer(w / 2) for e, w in zip(b['els'], b['w']))
    return {n: unary_union(g) for n, g in out.items()}


def test_every_net_is_one_piece(routed):
    B, L, _ = routed
    for net, g in copper(L).items():
        pads = [Polygon(q) for p in B['pads'] if p['net'] == net for q in p['poly']]
        assert unary_union([g, *pads]).geom_type == 'Polygon', net


def test_clearances(routed):
    B, L, _ = routed
    assert not L['violations']
    cu, free = copper(L), Polygon(B['outline'][0][0], B['outline'][0][1:])
    nets = sorted(cu)
    for i, a in enumerate(nets):
        assert free.buffer(-RULES.clearance + 2e-3).contains(cu[a])
        for b in nets[i + 1:]:
            assert cu[a].distance(cu[b]) >= RULES.clearance_reduced - 2e-3


def test_teardrops_and_fillets_stay_clear(routed):
    B, L, _ = routed
    cu = copper(L)
    for net, poly in teardrops(B, L)[0] + corner_fillets(B, L):
        g = Polygon(poly).buffer(0)
        assert all(g.distance(c) >= RULES.clearance_reduced - 5e-3 for n, c in cu.items() if n != net)


def test_a_net_keeps_its_own_clearance():
    cfg = small.config()
    cfg.nets = {'N3': 1.0}
    RULES.use(cfg.rules, cfg.nets)
    try:
        B = plain(board.prepare(small.raw(), cfg))
        found = [r for r in (search.search(B, s, 30) for s in range(3)) if r]
        T = plain(min(found, key=lambda r: r[1])[0])
        L = plain(arcs.fit(B, T, plain(curves.smooth(B, T, plain(place.place(B, T))))))
        added = teardrops(B, L)[0] + corner_fillets(B, L)
    finally:
        RULES.use(cfg.rules)
    assert not L['violations']
    parts = [(n, g) for n, g in copper(L).items()] + [(n, Polygon(q).buffer(0)) for n, q in added] + \
        [(p['net'], Polygon(q)) for p in B['pads'] for q in p.get('poly', [])]
    gap = min(g.distance(h) for n, g in parts if n == 'N3' for m, h in parts if m != 'N3')
    assert gap >= 1.0 * cfg.rules.scale - 5e-3


def test_a_part_with_closer_pads_sets_the_clearance_beside_it():
    raw, cfg = small.raw(), small.config()
    cfg.nets = {'N3': 3.0}                      # the pads of A are 2.4 mm apart
    RULES.use(cfg.rules, cfg.nets)
    try:
        B = board.prepare(raw, cfg)
        pads = {(p['ref'], p['num']): p for p in B['pads']}
        beside, away = pad_extra(B, 'N3', pads['A', '2']), pad_extra(B, 'N3', pads['C', '1'])
    finally:
        RULES.use(cfg.rules)
    assert RULES.clearance + beside == pytest.approx(2.4 * cfg.rules.scale, abs=0.1)
    assert RULES.clearance + away == pytest.approx(3.0 * cfg.rules.scale)


def test_a_net_setting_without_a_net_is_refused():
    cfg = small.config()
    cfg.nets = {'HV': 1.0}
    with pytest.raises(board.BoardError, match='nets.HV matches no net'):
        board.prepare(small.raw(), cfg)


def test_order_in_the_file_does_not_matter():
    cfg, raw = small.config(), small.raw()
    shuffled = small.raw()
    for k in ('pads', 'edges', 'footprints'):
        random.Random(1).shuffle(shuffled[k])
    ring = shuffled['outline'][0][0]
    shuffled['outline'][0][0] = ring[2:] + ring[:2]
    assert board.prepare(raw, cfg) == board.prepare(shuffled, cfg)


def test_size_does_not_matter():
    """A board and rules four times the size give the same solver input."""
    a, b = (board.prepare(small.raw(k), small.config(k)) for k in (1.0, 4.0))
    for p, q in zip(a['pads'], b['pads']):
        assert p['pos'] == pytest.approx(q['pos'])


def test_unknown_part_and_split_outline():
    cfg = small.config()
    cfg.parts.cutouts = ['LA*']
    with pytest.raises(board.BoardError, match='matches no footprint'):
        board.prepare(small.raw(), cfg)
    raw = small.raw()
    raw['outline'] *= 2
    with pytest.raises(board.BoardError, match='2 outlines'):
        board.prepare(raw, small.config())


def slotted(angle, ref='S1'):
    dx, dy = 2 * math.cos(angle), 2 * math.sin(angle)
    return {'ref': ref, 'num': '', 'net': '', 'pos': [35.0, 20.0], 'npth': True, 'size': [6.0, 2.0], 'angle': 0.0,
            'drill': 2.0, 'slot': [[35.0 - dx, 20.0 - dy], [35.0 + dx, 20.0 + dy]]}


@pytest.mark.parametrize('angle', [0.0, 0.7, math.pi / 2])
def test_a_slotted_hole_is_part_of_the_outline(angle):
    raw = small.raw()
    p = slotted(angle)
    raw['pads'].append(p)
    raw['footprints'].append({'ref': 'S1', 'pos': p['pos'], 'rot': 0.0, 'fpid': 'lib:S1'})
    B = board.prepare(raw, small.config())
    k = B['scale']
    want = LineString(p['slot']).buffer(1.0)
    holes = [Polygon([(x / k, y / k) for x, y in r]) for r in B['outline'][0][1:]]
    assert min(h.symmetric_difference(want).area for h in holes) < 0.02
    drawn = exact_outline([e for e in B['edges'] if e['ref'] == 'S1'])
    assert drawn.length / k == pytest.approx(want.exterior.length, rel=0.01)
    assert drawn.hausdorff_distance(LineString([(x * k, y * k) for x, y in want.exterior.coords])) < 0.02 * k


def test_holes_that_share_a_reference_are_all_replaced():
    raw = small.raw()
    raw['pads'] = [p for p in raw['pads'] if p['ref'] != 'H1']
    raw['footprints'] = [f for f in raw['footprints'] if f['ref'] != 'H1']
    raw['outline'][0][2:] = [small.circle(x, 26.0, 1.0) for x in (15.0, 35.0)]
    raw['footprints'] += [{'ref': 'H1', 'pos': [x, 26.0], 'rot': 0.0, 'fpid': 'lib:Post'} for x in (15.0, 35.0)]
    cfg = small.config()
    cfg.parts.holes = {'Post': 3.0}
    B = board.prepare(raw, cfg)
    assert len(B['outline'][0]) == 2 and sum(p['npth'] for p in B['pads']) == 2
    cfg.parts.holes = {'Pots': 3.0}
    with pytest.raises(board.BoardError, match='Pots matches no footprint'):
        board.prepare(raw, cfg)


def test_pads_that_share_a_number_stay_apart():
    raw = small.raw()
    pads = [p for p in raw['pads'] if p['ref'] == 'A'][:2]
    pads[1].update(num=pads[0]['num'], net=pads[0]['net'])
    B = board.prepare(raw, small.config())
    nums = [p['num'] for p in B['pads'] if p['ref'] == 'A']
    assert len(set(nums)) == len(nums) == 5


def test_stricter_kicad_limits_are_named():
    limits = {'hole clearance': 0.25, 'edge clearance': 0.1, 'track width': 0.2}
    notes = board.stricter(limits, small.config().rules)
    assert len(notes) == 1 and '0.25 mm hole clearance' in notes[0]


def test_copper_it_cannot_route_around_is_refused():
    board.unsupported({'zones': 0, 'vias': 0})
    with pytest.raises(board.BoardError, match='2 vias'):
        board.unsupported({'zones': 0, 'vias': 2})


def test_tracks_to_both_contacts_of_a_cutout_do_not_swap():
    cfg = small.config()
    cfg.parts.cutouts = ['L']
    RULES.use(cfg.rules)
    B = plain(board.prepare(small.raw(with_cutout=True), cfg))
    sk = search.Sketch(B)
    s, c1, c2 = sk.by_pad['L', '1'], sk.contact['L', '1'], sk.contact['L', '2']
    checked = 0
    for t in range(len(sk.tris)):
        if s.id not in sk.tris[t]:
            continue
        d = sum(sk.sites[v].c - s.c for v in sk.tris[t] if v != s.id)
        if abs(d[0]) < abs(d[1]):          # beside the cutout, between its contacts
            continue
        vs, side = sk.ccw(t)
        m = vs.index(s.id)
        k = next(k for k, (q, _) in side.items() if q == (m + 1) % 3)      # the side facing the cutout
        i, j = sk.mesh.edges[k]
        sk.order[k], sk.xs = [0, 1], {0: (k, 'N2', 2.0), 1: (k, 'N4', 2.0)}
        up = [('v', s.id, c1), ('x', 0), 'N2'], [('v', s.id, c2), ('x', 1), 'N4']
        i_is_above = sk.sites[i].c[1] < sk.sites[j].c[1]       # y points down; contact 1 is above
        assert sk.chords_cross(t, *up) == (not i_is_above)
        sk.order[k] = []
        checked += 1
    assert checked


@pytest.fixture
def sketch():
    cfg = small.config()
    RULES.use(cfg.rules)
    B = plain(board.prepare(small.raw(), cfg))
    return next(n for n in (search.Negotiation(B, s) for s in range(3)) if n.negotiate(30))


def test_the_score_does_not_depend_on_the_order_nets_were_routed_in(sketch):
    was = refine.Taut(sketch).cost()
    sketch.routed = dict(reversed(sketch.routed.items()))
    assert refine.Taut(sketch).cost() == pytest.approx(was, abs=2.0)      # equally short shapes differ a little


def test_taut_tracks_keep_their_pitch(sketch):
    t, xs = refine.Taut(sketch), sketch.sk.xs
    for k, o in enumerate(sketch.sk.order):
        for a, b in zip(o, o[1:]):
            if xs[a][1] != xs[b][1]:
                foreign = sum(xs[p][1] != xs[q][1] for p, q in zip(o, o[1:]))
                room = (t.spans[k][3] - t.spans[k][2]) / foreign
                assert np.linalg.norm(t.pos[a] - t.pos[b]) > min(RULES.width + RULES.clearance, room) - 1e-3


def test_refining_never_costs_more_and_leaves_no_crossing(sketch):
    was = refine.Taut(sketch).cost()
    cost = refine.refine(sketch, passes=1)
    assert cost <= was + 1e-6
    assert refine.Taut(sketch).cost() == pytest.approx(cost, rel=1e-6)
    assert not sketch.conflicts()[0]


def test_bends_ignore_small_kinks():
    assert refine.bends(np.array([[0, 0], [5, .1], [10, 0]]))[0] == 0
    assert refine.bends(np.array([[0, 0], [10, 0], [10, 10.]]))[0] == pytest.approx(np.pi / 2)
