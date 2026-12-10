import fcntl
from pathlib import Path

import compare
import envkey
import pytest


def test_parse_source_kinds():
    assert compare.parse_source('git:abc123') == compare.Source('git', 'abc123')
    assert compare.parse_source('pypi:1.23.0') == compare.Source('pypi', '1.23.0')
    assert compare.parse_source('wheel:/tmp/w') == compare.Source('wheel', '/tmp/w')


@pytest.mark.parametrize('spec', ['', 'abc', 'git:', 'svn:1', 'pypi'])
def test_parse_source_rejects_bad_spec(spec):
    with pytest.raises(ValueError):
        compare.parse_source(spec)


def test_selection_default_excludes_competitors_but_keeps_serpyco():
    expr = compare.selection_expr(False, None)
    for name in ('mashumaro', 'msgspec', 'orjson', 'ormsgpack', 'pydantic', 'marshmallow'):
        assert f'not {name}' in expr
    assert 'serpyco_rs' not in expr


def test_selection_all_and_k():
    assert compare.selection_expr(True, None) is None
    assert compare.selection_expr(True, 'codec') == 'codec'
    anded = compare.selection_expr(False, 'codec or flatten')
    assert anded.startswith('(codec or flatten) and not mashumaro')


def test_cache_key_stable_and_distinct():
    assert envkey.cache_key('a', 'b') == envkey.cache_key('a', 'b')
    assert envkey.cache_key('a', 'b') != envkey.cache_key('a', 'c')
    assert envkey.cache_key('ab', 'c') != envkey.cache_key('a', 'bc')
    assert len(envkey.cache_key('a')) == 16


def test_no_cache_dirs_distinct_per_side(tmp_path: Path):
    args = (tmp_path, 'run1')
    base = compare.cache_paths(*args, 'base', 'sha-fast', 'key', no_cache=True)
    head = compare.cache_paths(*args, 'head', 'sha-fast', 'key', no_cache=True)
    assert set(base).isdisjoint(head)


def test_cache_dirs_shared_for_equal_sources(tmp_path: Path):
    base = compare.cache_paths(tmp_path, 'r1', 'base', 'sha-fast', 'key', no_cache=False)
    head = compare.cache_paths(tmp_path, 'r2', 'head', 'sha-fast', 'key', no_cache=False)
    assert base == head


@pytest.fixture
def no_subprocess(monkeypatch):
    def boom(*a, **k):
        raise AssertionError('subprocess must not run')

    monkeypatch.setattr(compare, 'run', boom)


@pytest.mark.parametrize(
    'argv',
    [
        ['--base', 'git:aaa', '--head', 'pypi:1.0'],
        ['--base', 'git:aaa', '--head', 'wheel:/x'],
        ['--base', 'nonsense', '--head', 'git:bbb'],
        ['--base', 'git:aaa', '--head', 'git:bbb', '--reps', '0'],
    ],
)
def test_main_rejects_bad_args_without_running(argv, tmp_path, no_subprocess, capsys):
    assert compare.main([*argv, '--workdir', str(tmp_path), '--run-id', 'r']) == 1
    assert 'error:' in capsys.readouterr().err


def test_main_writes_exit_code_on_failure(tmp_path, no_subprocess):
    argv = ['--base', 'git:a', '--head', 'pypi:1', '--workdir', str(tmp_path), '--run-id', 'r']
    assert compare.main(argv) == 1
    assert (tmp_path / 'runs' / 'r' / 'exit_code').read_text().strip() == '1'
    assert (tmp_path / 'last').is_symlink()


def test_main_rejects_concurrent_run(tmp_path, no_subprocess, capsys):
    with (tmp_path / '.lock').open('w') as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        argv = ['--base', 'git:a', '--head', 'git:b', '--workdir', str(tmp_path), '--run-id', 'r']
        assert compare.main(argv) == 1
    assert 'another run' in capsys.readouterr().err


def _plan(key):
    return compare.SidePlan('x', compare.Source('git', 'a'), 'a', 'id', 'wid', key)


@pytest.mark.parametrize(
    ('keys', 'no_cache', 'expected'),
    [(('k', 'k'), False, True), (('k', 'k'), True, False), (('k', 'j'), False, False)],
)
def test_head_reuses_base(keys, no_cache, expected):
    assert compare.head_reuses_base([_plan(keys[0]), _plan(keys[1])], no_cache) is expected


def test_failed_results_parse_leaves_no_cache_entry(tmp_path, monkeypatch):
    results = tmp_path / 'results' / 'k'

    def broken(_):
        raise ValueError('bad profile')

    monkeypatch.setattr(compare, 'load_results', broken)

    def fill(tmp):
        compare.load_results(tmp)
        (tmp / 'meta.json').write_text('{}')

    with pytest.raises(ValueError):
        compare.atomic_dir(results, fill)
    assert not results.exists()


PYTEST_OUT = """\
bench/test_encoders.py::test_dump_simple_types
=========================== short test summary info ============================
ERROR bench/test_codec_encoders.py - ImportError: cannot import name 'Pattern' from 'serpyco_rs.metadata'
ERROR bench/other.py - ModuleNotFoundError: No module named 'x'
!!!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!!!
"""


def test_parse_collection_errors():
    assert compare.parse_collection_errors(PYTEST_OUT) == [
        ('bench/test_codec_encoders.py', "ImportError: cannot import name 'Pattern' from 'serpyco_rs.metadata'"),
        ('bench/other.py', "ModuleNotFoundError: No module named 'x'"),
    ]
    assert compare.parse_collection_errors('bench/a.py::t\n') == []


def test_base_gaps_note():
    note = compare.base_gaps_note([('bench/a.py', 'ImportError: x')], 2, '/res/failed.txt', '/logs/r1')
    assert note == (
        'base gaps, absent from base results: 1 collection errors (bench/a.py: ImportError: x), '
        '2 run-time failures (ids in /res/failed.txt); run log /logs/r1'
    )
    assert compare.base_gaps_note([], 0, 'f', 'l') is None
    assert '1 run-time failures' in compare.base_gaps_note([], 1, 'f', 'l')


def test_base_gaps_note_caps_modules():
    errors = [(f'bench/m{i}.py', 'E') for i in range(5)]
    note = compare.base_gaps_note(errors, 0, 'f', 'l')
    assert 'bench/m2.py' in note and 'bench/m3.py' not in note
    assert '5 collection errors' in note and '...and 2 more' in note


@pytest.mark.parametrize(('failed', 'collected', 'expected'), [(0, 10, False), (5, 10, False), (6, 10, True)])
def test_too_many_failures(failed, collected, expected):
    assert compare.too_many_failures(failed, collected) is expected


def test_measure_script_tolerance():
    strict = compare.measure_script('py', tolerant=False)
    tolerant = compare.measure_script('py', tolerant=True)
    assert '|| exit 1' in strict
    assert '|| echo "$id" >> "$2"' in tolerant and 'exit 1' not in tolerant
    assert tolerant.endswith('&& touch "$1"')
