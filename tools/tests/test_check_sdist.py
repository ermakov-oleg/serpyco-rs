import io
import tarfile

import pytest
from check_sdist import main


def _make_sdist(path, names):
    with tarfile.open(path, 'w:gz') as tar:
        for name in names:
            info = tarfile.TarInfo(f'serpyco_rs-1.0/{name}')
            info.size = 1
            tar.addfile(info, io.BytesIO(b'x'))
    return str(path)


CLEAN = ['Cargo.toml', 'pyproject.toml']


@pytest.mark.parametrize(
    'bad',
    [
        'bench/scenarios/data/x.jsonl.gz',
        'bench/scenarios/data/holdout/MANIFEST.json',
        'bench/scenarios/vendor.py',
        'bench/scenarios/__init__.py',
        'bench/test_scenarios.py',
        'tests/test_bench_scenarios.py',
    ],
)
def test_check_sdist_rejects(tmp_path, bad, capsys):
    path = _make_sdist(tmp_path / 'a.tar.gz', [*CLEAN, bad])
    assert main([path]) == 1
    assert bad in capsys.readouterr().out


def test_check_sdist_accepts_clean(tmp_path, capsys):
    path = _make_sdist(tmp_path / 'a.tar.gz', [*CLEAN, 'bench/pgo_train.py', 'tests/test_simple.py'])
    assert main([path]) == 0
    assert 'bytes' in capsys.readouterr().out


@pytest.mark.parametrize('names', [[], ['Cargo.toml'], ['pyproject.toml', 'src/lib.rs']])
def test_check_sdist_rejects_missing_floor(tmp_path, names, capsys):
    path = _make_sdist(tmp_path / 'a.tar.gz', names)
    assert main([path]) == 1
    assert 'missing from sdist' in capsys.readouterr().out
