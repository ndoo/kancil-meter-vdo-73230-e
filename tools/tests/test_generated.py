import sys

import gen_lib


def test_the_library_in_the_repository_is_up_to_date(root, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['gen_lib.py', str(tmp_path)])
    gen_lib.main()
    made = [f for f in tmp_path.rglob('*') if f.is_file()]
    assert len(made) == len(gen_lib.FOOTPRINTS) + 3
    for f in made:
        kept = root / f.relative_to(tmp_path)
        assert kept.read_text() == f.read_text(), f'{kept.name}: run tools/gen_lib.py'
