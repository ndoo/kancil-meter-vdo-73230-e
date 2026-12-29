import pytest

from flexroute import cli, config


def load(tmp_path, text):
    f = tmp_path / 'c.toml'
    f.write_text(text)
    return config.load(f)


def test_defaults_and_paths(tmp_path):
    c = load(tmp_path, 'board = "b.kicad_pcb"\n[rules]\nwidth = 2\nclearance = 0.3')
    assert c.board == (tmp_path / 'b.kicad_pcb').resolve()
    assert c.rules.scale == 1


@pytest.mark.parametrize('text, message', [
    ('', 'board: missing'),
    ('board = "b"\nbord = 1', 'bord: unknown'),
    ('board = "b"\n[rules]\nwidht = 1', 'rules.widht: unknown'),
    ('board = "b"\n[rules]\nwidth = "2"', 'expected a number'),
    ('board = "b"\n[rules]\nclearance = -0.1', 'below'),
    ('board = "b"\n[rules]\nclearance = 0.2', 'rules.width: missing'),
    ('board = "b"\n[rules]\nwidth = 0.5', 'rules.clearance: missing'),
    ('board = "b"\n[rules]\nwidth = 0.5\nneck_floor = 1', 'neck_floor is larger than rules.width'),
    ('board = "b"\n[rules]\nwidth = 0.5\nclearance = 0.2\n[nets.A]\nclearance = 0.1', 'nets.A.clearance: 0.1 is below'),
    ('board = "b"\n[rules]\nwidth = 0.5\nclearance = 0.2\n[nets.A]\nwidth = 1', 'nets.A: give it a clearance'),
])
def test_mistakes_are_named(tmp_path, text, message):
    with pytest.raises(config.ConfigError, match=message):
        load(tmp_path, text)


def test_rules_left_out_follow_the_width_and_clearance():
    a, b = config.Rules(width=0.2, clearance=0.1), config.Rules(width=2.0, clearance=0.1)
    assert b.bend_radius == pytest.approx(10 * a.bend_radius)
    assert a.width_min == a.neck_floor == 0.1
    assert a.clearance_reduced == a.pad_clearance_reduced == 0.1


def test_params_lists_values_of_a_config(tmp_path, capsys):
    f = tmp_path / 'c.toml'
    f.write_text('board = "b"\n[rules]\nwidth = 0.4\nclearance = 0.2')
    assert cli.main(['params']) == 0 and '10 x width' in capsys.readouterr().out
    assert cli.main(['params', str(f)]) == 0 and '10 x width' not in capsys.readouterr().out


def test_solver_units():
    r = config.Rules(width=0.5, neck_floor=0.3, width_min=0.2, width_step=0.05).solver()
    assert r.width == 2 and r.widths[-1] == pytest.approx(0.8) and len(r.widths) == 7
    assert r.bundle_angle == 30


def test_roles_match_reference_or_footprint():
    p = config.Parts(edge_connectors=['J1'], cutouts=['Bulb*'], holes={'Post*': 4.0})
    assert p.role('J1', 'x:y') == 'edge_connector'
    assert p.role('LA1', 'lib:Bulb_B8') == 'cutout'
    assert p.role('J2', 'x:y') is None
    assert p.hole_diameter('H1', 'lib:Post4') == 4.0


def test_violations_are_reported_in_millimetres():
    v = ['track to track', 'A', 'B', '0.8', '[40.0, 20.0]', '1', '2']
    assert cli._violation(v, 4.0) == 'track to track: A and B, 0.200 mm at (10.0, 5.0)'
    assert (cli._violation(['bend radius', 'A', "('v', 3)", '1.0', '[4.0, 8.0]'], 4.0)
            == 'bend radius: A, 0.250 mm at (1.0, 2.0)')


def test_the_larger_clearance_of_two_nets_counts(tmp_path):
    c = load(tmp_path, 'board = "b"\n[rules]\nwidth = 0.5\nclearance = 0.2\n[nets."HV*"]\nclearance = 1.0')
    active = config._Active()
    active.use(c.rules, c.nets)
    assert active.extra('HV1', 'A') == active.extra('A', 'HV1') == pytest.approx(4 * 0.8)
    assert active.extra('HV1', 'HV1') == active.extra('A', 'B') == 0
    active.use(c.rules)
    assert active.extra('HV1', 'A') == active.extra_max == 0
