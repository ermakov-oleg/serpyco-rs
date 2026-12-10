from pathlib import Path

import compare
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
    assert compare.cache_key('a', 'b') == compare.cache_key('a', 'b')
    assert compare.cache_key('a', 'b') != compare.cache_key('a', 'c')
    assert compare.cache_key('ab', 'c') != compare.cache_key('a', 'bc')
    assert len(compare.cache_key('a')) == 16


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
