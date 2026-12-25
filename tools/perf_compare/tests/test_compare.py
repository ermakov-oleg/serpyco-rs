import fcntl
from pathlib import Path

import compare
import envkey
import pytest
from callgrind_out import Counts
from report import MatrixResult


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


def _ctx(tmp_path, *extra):
    argv = ['--base', 'git:a', '--head', 'git:b', '--workdir', str(tmp_path), '--run-id', 'r', *extra]
    return compare.Ctx(compare.parse_args(argv), 'r')


def _collect_argv(monkeypatch, ctx, **kw):
    seen = []

    def fake_capture(cmd, log, **_):
        seen.append(cmd)
        return 'bench/a.py::t[x]\nbench/a.py::t[y]\n'

    monkeypatch.setattr(compare, 'capture', fake_capture)
    ids, _ = compare.collect_ids(ctx, 'head', Path('/v'), Path('/bw'), kw.pop('expr', None), **kw)
    return seen[0], ids


def test_default_collect_deselects_final_holdout_and_competitors(tmp_path, monkeypatch):
    cmd, _ = _collect_argv(monkeypatch, _ctx(tmp_path), expr='codec')
    assert cmd[cmd.index('-m', 3) + 1] == 'not final_holdout and not competitor'
    assert cmd[cmd.index('-k') + 1] == 'codec'


def test_matrix_ids_bypass_k_and_marker_selection(tmp_path, monkeypatch):
    cmd, ids = _collect_argv(monkeypatch, _ctx(tmp_path), expr=None, matrix=['bench/a.py::t[y]', 'bench/a.py::nope'])
    assert '-k' not in cmd and '-m' not in cmd[3:]  # cmd[:3] is `python -m pytest`
    assert ids == ['bench/a.py::t[y]']


def test_matrix_changes_results_key():
    sels = [compare.matrix_selection(['a', 'b']), compare.matrix_selection(['a', 'c'])]
    keys = [envkey.results_key('i', 'f', 'b', s, 2) for s in sels]
    assert keys[0] != keys[1]
    assert sels[0].startswith('matrix:')


def test_matrix_exit_code():
    ok = MatrixResult([], [], [], None, None)
    assert compare.matrix_exit_code(ok) == 0
    assert compare.matrix_exit_code(MatrixResult([], ['a'], [], None, None)) == 3
    assert compare.matrix_exit_code(MatrixResult([], [], ['a'], None, None)) == 3


def test_main_exit_code_3_on_missing_matrix_row(tmp_path, monkeypatch):
    monkeypatch.setattr(compare, 'pipeline', lambda *_: ('report', 3))
    argv = ['--base', 'git:a', '--head', 'git:b', '--workdir', str(tmp_path), '--run-id', 'r']
    assert compare.main(argv) == 3
    assert (tmp_path / 'runs' / 'r' / 'report.txt').read_text() == 'report'
    assert (tmp_path / 'runs' / 'r' / 'exit_code').read_text().strip() == '3'


@pytest.mark.parametrize('extra', [['-k', 'x'], ['--all']])
def test_matrix_with_k_or_all_is_a_usage_error(extra, tmp_path, capsys):
    argv = ['--base', 'git:a', '--head', 'git:b', '--workdir', str(tmp_path), '--run-id', 'r']
    with pytest.raises(SystemExit) as e:
        compare.parse_args([*argv, '--matrix', 'm.txt', *extra])
    assert e.value.code == 2
    assert '--matrix' in capsys.readouterr().err
    assert not (tmp_path / 'runs').exists()


def test_uv_python_asks_for_the_gil_build():
    assert compare.uv_python('3.14') == '3.14+gil'
    assert compare.uv_python('3.14t') == '3.14t'


def test_pgo_sync_groups():
    assert compare.pgo_sync_groups('[dependency-groups]\ndev = []\npgo = ["x"]\n') == ['dev', 'pgo']
    assert compare.pgo_sync_groups('[dependency-groups]\ndev = []\n') == ['dev']
    assert compare.pgo_sync_groups('[project]\nname = "x"\n') == ['dev']


def _plan_for(ctx, side, sha, monkeypatch):
    monkeypatch.setattr(ctx, 'git', lambda name, args: '')
    src = compare.Source('git', sha)
    return compare.plan_side(ctx, side, src, sha, fingerprint='f', bench_content='b', expr=None, rustc='1')


def test_side_build_modes_in_wheel_id(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, '--base-build', 'fast', '--head-build', 'pgo')
    base = _plan_for(ctx, 'base', 'abc', monkeypatch)
    head = _plan_for(ctx, 'head', 'abc', monkeypatch)
    assert base.wheel_id == 'abc-fast-py3.14-rustc1'
    assert head.wheel_id == 'abc-pgo-py3.14-rustc1'
    assert base.key != head.key
    assert compare.header_mode('fast', 'pgo') == 'mixed'
    assert compare.header_mode('pgo', 'pgo') == 'PGO'
    assert compare.header_mode('fast', 'fast') == 'non-PGO'


def test_fast_sets_both_sides_and_published_sides_count_as_pgo(tmp_path):
    ctx = _ctx(tmp_path, '--fast')
    git, pypi = compare.Source('git', 'a'), compare.Source('pypi', '1')
    assert compare.side_mode(ctx.args, 'base', git) == 'fast'
    assert compare.side_mode(ctx.args, 'head', pypi) == 'pgo'
    assert compare.side_mode(_ctx(tmp_path).args, 'head', git) == 'pgo'


@pytest.mark.parametrize('extra', ['--base-build', '--head-build'])
def test_fast_conflicts_with_side_build(extra, tmp_path, capsys):
    argv = ['--base', 'git:a', '--head', 'git:b', '--workdir', str(tmp_path), '--run-id', 'r']
    with pytest.raises(SystemExit) as e:
        compare.parse_args([*argv, '--fast', extra, 'pgo'])
    assert e.value.code == 2
    assert '--fast' in capsys.readouterr().err
    assert not (tmp_path / 'runs').exists()


@pytest.mark.parametrize(
    ('argv', 'name'),
    [
        (['--base', 'pypi:1.0', '--head', 'git:b', '--base-build', 'fast'], '--base-build'),
        (['--base', 'git:a', '--head', 'wheel:/w', '--bench-ref', 'x', '--head-build', 'pgo'], '--head-build'),
    ],
)
def test_side_build_rejected_for_non_git_side(argv, name, tmp_path):
    a = compare.parse_args([*argv, '--workdir', str(tmp_path)])
    with pytest.raises(ValueError, match=f'{name}.*fixed builds'):
        compare.validate(a)


def test_deterministic_training_detects_workload(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)

    def git(name, args):
        if args[-1].endswith('pgo_fixed.py'):
            raise compare.StepError(Path('x.log'))
        return ''

    monkeypatch.setattr(ctx, 'git', git)
    assert compare.has_deterministic_training(ctx, 'head', 'abc')
    monkeypatch.setattr(ctx, 'git', lambda name, args: (_ for _ in ()).throw(compare.StepError(Path('x.log'))))
    assert not compare.has_deterministic_training(ctx, 'head', 'abc')


def test_time_based_note_only_for_pgo_git_side_without_training(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, '--base-build', 'fast')
    monkeypatch.setattr(ctx, 'git', lambda name, args: (_ for _ in ()).throw(compare.StepError(Path('x.log'))))
    src = compare.Source('git', 'abc')
    for side in ('base', 'head'):
        compare.plan_side(ctx, side, src, 'abc', fingerprint='f', bench_content='b', expr=None, rustc='1')
    assert ctx.notes == ['head PGO training is time-based (non-deterministic)']


def _build_env(tmp_path, monkeypatch, side, *extra):
    ctx = _ctx(tmp_path, *extra)
    wt = tmp_path / 'wt'
    wt.mkdir(exist_ok=True)
    (wt / 'pyproject.toml').write_text('[dependency-groups]\ndev = []\npgo = []\n')
    monkeypatch.setattr(compare, 'ensure_worktree', lambda *a, **k: wt)
    calls = []
    monkeypatch.setattr(compare, 'run', lambda cmd, log, env=None, cwd=None, **k: calls.append((cmd, env)))
    compare.build_wheel(ctx, side, 'abc', tmp_path / 'out', 'pgo')
    return calls


def test_no_cache_target_dir_per_side(tmp_path, monkeypatch):
    env = {
        side: _build_env(tmp_path, monkeypatch, side, '--no-cache')[1][1]['CARGO_TARGET_DIR']
        for side in ('base', 'head')
    }
    assert env['base'] != env['head']
    assert env['base'].endswith('runs/r/work/base/target')
    shared = _build_env(tmp_path, monkeypatch, 'base')[1][1]['CARGO_TARGET_DIR']
    assert shared == str(tmp_path / 'target-pgo')


def test_build_wheel_groups_and_pgo_flag(tmp_path, monkeypatch):
    sync, build = _build_env(tmp_path, monkeypatch, 'base')
    assert sync[0][sync[0].index('--group') + 1 :][:3] == ['dev', '--group', 'pgo']
    assert '--pgo' in build[0]


MATRIX_TEXT = 'bench/a.py::t[x]\nbench/a.py::t[y] nogeo\n'


def _main_argv(tmp_path, *extra):
    return ['--base', 'git:a', '--head', 'git:b', '--workdir', str(tmp_path), '--run-id', 'r', *extra]


@pytest.mark.parametrize(
    ('text', 'msg'),
    [(None, 'm.txt'), ('', 'empty'), ('a::t\na::t\n', 'a::t')],
)
def test_main_bad_matrix_exits_2_before_taking_the_lock(text, msg, tmp_path, no_subprocess, capsys):
    m = tmp_path / 'm.txt'
    if text is not None:
        m.write_text(text)
    with (tmp_path / '.lock').open('w') as held:
        fcntl.flock(held, fcntl.LOCK_EX)  # a lock check would exit 1, not 2
        assert compare.main(_main_argv(tmp_path, '--matrix', str(m))) == 2
    assert msg in capsys.readouterr().err


def _pipeline_env(tmp_path, monkeypatch, *extra, base='git:aaa', head='git:bbb'):
    argv = ['--base', base, '--head', head, '--workdir', str(tmp_path), '--run-id', 'r', *extra]
    if base.startswith('pypi') or head.startswith('pypi'):
        argv += ['--bench-ref', 'bbb']
    ctx = compare.Ctx(compare.parse_args(argv), 'r')
    ctx.logs.mkdir(parents=True)
    monkeypatch.setattr(compare.shutil, 'which', lambda _: '/bin/codspeed')
    monkeypatch.setattr(ctx, 'git', lambda name, args: 'c0ffee0000\n' if 'rev-parse' in args else '')
    monkeypatch.setattr(compare, 'ensure_worktree', lambda *a, **k: tmp_path)
    monkeypatch.setattr(compare, 'host_fingerprint', lambda _: 'fp')
    monkeypatch.setattr(compare, 'rustc_id', lambda _: '1')
    monkeypatch.setattr(compare.envkey, 'bench_content_id', lambda _g, _s: 'bc')
    monkeypatch.setattr(compare, 'has_deterministic_training', lambda *_: True)
    return ctx


def test_pipeline_matrix_passes_nodes_and_keys_results_by_matrix(tmp_path, monkeypatch):
    ctx = _pipeline_env(tmp_path, monkeypatch, '--matrix', str(tmp_path / 'dev.txt'))
    rows = compare.parse_matrix(MATRIX_TEXT)
    seen = []

    def fake_run_side(ctx_, plan, bench_wt, *, fingerprint, expr, matrix=None):
        seen.append((plan.key, expr, matrix))
        counts = [{r.node: Counts(100, 1) for r in rows}] * 2
        return counts, {'version': '1', 'file': '/f'}, tmp_path / plan.side

    monkeypatch.setattr(compare, 'run_side', fake_run_side)
    text, code = compare.pipeline(ctx, compare.Source('git', 'aaa'), compare.Source('git', 'bbb'), rows)
    nodes = ['bench/a.py::t[x]', 'bench/a.py::t[y]']
    assert all(m == nodes for _, _, m in seen)
    assert all(e == compare.matrix_selection(nodes) and e.startswith('matrix:') for _, e, _ in seen)
    assert 'selection: matrix:dev.txt' in text and code == 0


def test_pipeline_mixed_header_and_per_side_unequal_pair_note(tmp_path, monkeypatch):
    ctx = _pipeline_env(tmp_path, monkeypatch, '--base-build', 'fast', base='git:aaa', head='pypi:1.2.3')

    def fake_run_side(ctx_, plan, bench_wt, *, fingerprint, expr, matrix=None):
        return (
            [{'bench/a.py::t': Counts(100, 1)}] * 2,
            {'version': '9.9', 'file': f'/{plan.side}'},
            tmp_path / plan.side,
        )

    monkeypatch.setattr(compare, 'run_side', fake_run_side)
    text, _ = compare.pipeline(ctx, compare.Source('git', 'aaa'), compare.Source('pypi', '1.2.3'), None)
    assert 'mode: mixed' in text
    assert 'base: git:c0ffee0000 non-PGO (serpyco_rs 9.9 from /base)' in text
    assert 'head: pypi:1.2.3 (published wheel) (serpyco_rs 9.9 from /head)' in text
    assert 'note: unequal pair: the base non-PGO build is compared with a published/CI wheel' in text
    assert 'head non-PGO' not in text
