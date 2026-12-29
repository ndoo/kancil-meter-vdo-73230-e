import small

from flexroute import arcs, board, build, curves, place, search


def test_the_cheapest_route_that_breaks_no_rule_is_kept(tmp_path, monkeypatch):
    """Later routes are finished only when the first breaks a rule."""
    left = {'a': 2, 'b': 1, 'c': 0, 'd': 0}
    monkeypatch.setattr(board, 'read', lambda *a: {'scale': 1.0})
    monkeypatch.setattr(search, 'ranked', lambda *a: [(float(i), t) for i, t in enumerate(left)])
    monkeypatch.setattr(place, 'place', lambda B, T: T)
    monkeypatch.setattr(curves, 'smooth', lambda B, T, P: T)
    monkeypatch.setattr(arcs, 'fit', lambda B, T, C: {'route': T, 'violations': [T] * left[T]})

    class Here:                      # the patched stages exist only in this process
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass
        map = staticmethod(lambda f, *a: list(map(f, *a)))
    monkeypatch.setattr(build, 'ProcessPoolExecutor', Here)
    run = build.Build(small.config(), tmp_path, say=lambda *a: None)
    assert run.run()[1]['route'] == 'c'
    assert (tmp_path / 'layout-4.json').exists()
    left['a'] = 0
    run = build.Build(small.config(), tmp_path / 'clean', say=lambda *a: None)
    assert run.run()[1]['route'] == 'a'
    assert not (tmp_path / 'clean' / 'layout-2.json').exists()
