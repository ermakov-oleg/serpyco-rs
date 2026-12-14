import importlib.util
import itertools
import sys

import pytest
from bench import pgo_train, pgo_workload
from bench.pgo_workload import COVERAGE, FLOOR, CoverageLoop, Unit, mutations, run_invalid, run_unit, shard, units
from bench.scenarios import load_scenario, scenario_names
from serpyco_rs import Serializer


def test_units_cover_every_training_scenario_op():
    got = {(u.scenario, u.op) for u in units()}
    want = {(n, op) for n in scenario_names('train') for op in load_scenario(n).ops}
    assert want <= got


def test_shard_is_a_deterministic_partition():
    us = units()
    costs = {(u.scenario, u.op): float(len(u.op)) for u in us}
    parts = [shard(us, costs, i, 3) for i in range(3)]
    assert sorted(itertools.chain.from_iterable(parts), key=repr) == sorted(us, key=repr)
    assert parts == [shard(us, costs, i, 3) for i in range(3)]


def test_invalid_mutation_that_loads_fails(monkeypatch):
    sc = load_scenario('github_rest_repo')
    monkeypatch.setattr(pgo_workload, 'mutations', lambda s: [('json', s.docs[0])])  # valid doc
    with pytest.raises(AssertionError):
        run_invalid(sc, 1)


def test_mutations_raise_validation_error():
    for n in scenario_names('train'):
        sc = load_scenario(n)
        if {'dict_load', 'json_load', 'msgpack_load'} & set(sc.ops):
            run_invalid(sc, len(mutations(sc)))  # cycles through every emitted (path, payload) pair


def test_run_unit_smoke():
    run_unit(Unit('github_rest_repo', 'json_load', 1))


def test_invalid_units_scheduled():
    inv = {u.scenario for u in units() if u.op == 'invalid_load'}
    load_ops = {'dict_load', 'json_load', 'msgpack_load'}
    assert inv == {n for n in scenario_names('train') if load_ops & set(load_scenario(n).ops)}


def test_tagged_scenarios_have_a_wrong_discriminator_mutation():
    for n in scenario_names('train'):
        sc = load_scenario(n)
        if sc.group == 'tagged':
            assert len(mutations(sc)) >= 4 * 3, n


def _prefixes(tier):
    return {u.scenario.split(':')[0] for u in units(tier=tier) if ':' in u.scenario} - {'text'}


def test_tier_selection():
    assert _prefixes('scenarios') == set()
    assert _prefixes('coverage') == {'coverage'}
    assert _prefixes('floor') == {'coverage', 'floor'}
    assert units() == units(tier='floor')
    for tier in pgo_workload.TIERS:
        assert {u.scenario for u in units(tier) if u.scenario.startswith('text:')} == {'text:sentences'}


def test_tier_env_and_flag(monkeypatch, capsys):
    monkeypatch.delenv('PGO_TIER', raising=False)
    pgo_workload.main(['--list'])
    assert 'floor:' in capsys.readouterr().out
    monkeypatch.setenv('PGO_TIER', 'coverage')
    pgo_workload.main(['--list'])
    out = capsys.readouterr().out
    assert 'coverage:' in out
    assert 'floor:' not in out
    pgo_workload.main(['--list', '--tier', 'scenarios'])
    assert ':' not in capsys.readouterr().out.replace('text:', '')


def test_coverage_loops_run():
    for prefix, loops in (('coverage', COVERAGE), ('floor', FLOOR), ('text', pgo_workload.TEXT)):
        for loop, op in ((c, op) for c in loops for op in c.ops):
            run_unit(Unit(f'{prefix}:{loop.name}', op, 1))


def test_never_loop_covers_load_and_dump_and_expects_errors():
    loop = next(c for c in COVERAGE if c.name == 'never')
    assert loop.expect_error
    assert set(loop.ops) == set(pgo_workload.ALL_OPS)


def test_coverage_loop_names_unique_and_deterministic():
    for loops in (COVERAGE, FLOOR):
        names = [c.name for c in loops]
        assert len(names) == len(set(names))
    spec = importlib.util.spec_from_file_location('bench._pgo_workload_again', pgo_workload.__file__)
    again = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = again  # dataclasses resolves annotations through sys.modules
    try:
        spec.loader.exec_module(again)
    finally:
        del sys.modules[spec.name]
    assert [repr(c.value) for c in again.COVERAGE + again.FLOOR] == [repr(c.value) for c in COVERAGE + FLOOR]


def test_solve_counts_hits_targets():
    names = [(n, op) for n in scenario_names('train') for op in load_scenario(n).ops]
    costs = dict.fromkeys(names, 1.0)
    counts = pgo_workload.solve_counts(costs, pgo_workload.TARGETS, 10_000.0)
    assert set(counts) == set(names)
    assert all(c >= 1 for c in counts.values())
    report = pgo_workload.mix_report(counts, costs)
    for dim, shares in pgo_workload.TARGETS.items():
        for key, want in shares.items():
            assert abs(report[f'{dim}.{key}'] - want) <= 0.02, (dim, key, report)


def test_mix_report_non_ascii_weighted(monkeypatch):
    sizes = {('a', 'x'): (10, 100), ('b', 'y'): (0, 100)}
    monkeypatch.setattr(pgo_workload, '_string_bytes', lambda name, op: sizes[(name, op)])
    assert pgo_workload.non_ascii_weighted({('a', 'x'): 2, ('b', 'y'): 1}) == 20 / 300


def test_non_ascii_bytes_counts_valid_json_loads_only(monkeypatch):
    loops = {
        'coverage:x': CoverageLoop('x', lambda: None, [], ('json_load',), 3),
        'coverage:bad': CoverageLoop('bad', lambda: None, [], ('json_load',), 1, expect_error=True),
    }
    monkeypatch.setattr(pgo_workload, '_doc_string_bytes', lambda name: {'a': (10, 100)}[name])
    monkeypatch.setattr(pgo_workload, '_loop_string_bytes', lambda scenario: (20, 50))
    monkeypatch.setattr(pgo_workload, '_find_loop', lambda scenario: loops[scenario])
    monkeypatch.setattr(
        pgo_workload,
        'units',
        lambda tier=None, text_share=None: (
            [Unit('coverage:x', 'json_load', 3), Unit('coverage:bad', 'json_load', 1)]
            + [Unit('coverage:x', 'dict_load', 9)]
        ),
    )
    counts = {('a', 'json_load'): 2, ('a', 'dict_load'): 5, ('a', 'invalid_load'): 7}
    assert pgo_workload.non_ascii_bytes(counts) == (10 * 2 + 20 * 3) / (100 * 2 + 50 * 3)


def test_loop_string_bytes_counts_utf8_bytes_of_keys_and_values(monkeypatch):
    loop = CoverageLoop('x', lambda: Serializer(dict[str, str]), {'k\u00e9': 'ab'}, ('json_load',), 1)
    monkeypatch.setattr(pgo_workload, '_find_loop', lambda scenario: loop)
    assert pgo_workload._loop_string_bytes.__wrapped__('coverage:x') == (2, 5)


def test_high_bit_bytes_counts_bytes_not_strings():
    assert pgo_workload._high_bit_bytes(iter(['ab', '\u0430\u0431'])) == (4, 6)


def test_frozen_tables_match_the_start_mix():
    report = pgo_workload.mix_report(pgo_workload.COUNTS, pgo_workload.COSTS)
    assert 0 < report['non_ascii_bytes'] < report['non_ascii_weighted']
    assert 0.01 <= report['coverage'] <= 0.02
    assert report['non_ascii_weighted'] >= 0.10
    for dim, shares in pgo_workload.TARGETS.items():
        for key, want in shares.items():
            assert abs(report[f'{dim}.{key}'] - want) <= 0.02, (dim, key, report)


def test_floor_loops_mass_is_bounded():
    scenario_mass = sum(pgo_workload.COSTS[k] * c for k, c in pgo_workload.COUNTS.items())
    assert pgo_workload._loop_costs(pgo_workload.COSTS, 'floor') <= 0.20 * scenario_mass


def test_scalar_loops_cover_the_guard_bench_shapes():
    loops = {c.name: c for c in FLOOR}
    assert loops['list_float'].value == [i * 1.5 for i in range(1000)]
    assert loops['list_bool'].value == [True, False] * 500
    assert {'dict_float', 'dict_bool'} <= {c.name for c in COVERAGE}
    for name in ('list_float', 'list_bool'):
        assert set(loops[name].ops) == set(pgo_workload.ALL_OPS) - {'query_params'}


def test_every_loop_has_costs():
    missing = [
        (f'{p}:{c.name}', op)
        for p, loops in (('coverage', COVERAGE), ('floor', FLOOR), ('text', pgo_workload.TEXT))
        for c in loops
        for op in c.ops
        if (f'{p}:{c.name}', op) not in pgo_workload.COSTS
    ]
    assert not missing


@pytest.mark.parametrize('percent', pgo_workload.TEXT_SHARES)
def test_frozen_text_counts_hit_their_target(percent):
    counts = pgo_workload.COUNTS
    got = pgo_workload.non_ascii_bytes(counts, text_share=percent) * 100
    assert percent <= got <= percent + 1
    assert pgo_workload.TEXT_COUNTS[percent] == pgo_workload.text_count_for(percent)


def test_text_loop_is_free_text_from_training_words():
    (loop,) = pgo_workload.TEXT
    assert len(loop.value) == 1000
    sizes = [len(s.encode()) for s in loop.value]
    assert 40 <= min(sizes) and max(sizes) <= 500
    assert sum(not s.isascii() for s in loop.value) > 950
    assert set(loop.ops) == {'json_load', 'msgpack_load', 'json_dump', 'msgpack_dump'}


def test_text_share_env_and_flag(monkeypatch, capsys):
    def count(*argv):
        pgo_workload.main(['--list', '--tier', 'scenarios', *argv])
        return {
            line.split()[2]
            for line in capsys.readouterr().out.splitlines()
            if line.startswith('text:sentences json_load')
        }

    monkeypatch.delenv('PGO_TEXT_SHARE', raising=False)
    assert count() == {f'count={pgo_workload.TEXT_COUNTS[pgo_workload.DEFAULT_TEXT_SHARE]}'}
    monkeypatch.setenv('PGO_TEXT_SHARE', '25')
    assert count() == {f'count={pgo_workload.TEXT_COUNTS[25]}'}
    assert count('--text-share', '40') == {f'count={pgo_workload.TEXT_COUNTS[40]}'}


def test_train_passes_text_share_env_to_every_shard(monkeypatch):
    procs = _FakeProcs([0] * pgo_train.SHARDS)
    monkeypatch.setenv('PGO_TEXT_SHARE', '40')
    monkeypatch.setattr(pgo_train.subprocess, 'Popen', procs.popen)
    assert pgo_train.main() == 0
    assert {kw['env']['PGO_TEXT_SHARE'] for _, kw in procs.spawned} == {'40'}


class _FakeProcs:
    def __init__(self, exit_codes):
        self.codes = iter(exit_codes)
        self.spawned = []
        self.live = 0
        self.max_live = 0

    def popen(self, argv, **kwargs):
        self.spawned.append((argv, kwargs))
        self.live += 1
        self.max_live = max(self.max_live, self.live)
        outer = self

        class Proc:
            def wait(self):
                outer.live -= 1
                return next(outer.codes)

        return Proc()


@pytest.mark.parametrize('exit_codes', [[0] * 7 + [1], [5] + [0] * 7])
def test_train_fails_when_a_shard_fails(monkeypatch, exit_codes):
    fake = _FakeProcs(exit_codes)
    monkeypatch.setenv('PGO_TRAIN_JOBS', '2')
    monkeypatch.setattr(pgo_train.subprocess, 'Popen', fake.popen)
    assert pgo_train.main() == 1
    assert len(fake.spawned) == 8  # every shard runs even after a failure


@pytest.mark.parametrize(('jobs', 'cpus', 'expected_live'), [('2', 14, 2), ('', 3, 3), ('', 64, 8), ('100', 4, 8)])
def test_train_shards_are_fixed_and_pinned(monkeypatch, jobs, cpus, expected_live):
    fake = _FakeProcs([0] * 8)
    monkeypatch.setenv('PGO_TRAIN_JOBS', jobs)
    monkeypatch.setattr(pgo_train.os, 'cpu_count', lambda: cpus)
    monkeypatch.setattr(pgo_train.subprocess, 'Popen', fake.popen)
    assert pgo_train.main() == 0
    assert [a for a, _ in fake.spawned] == [
        [sys.executable, '-m', 'bench.pgo_workload', '--shard', f'{i}/8'] for i in range(8)
    ]
    assert all(kw['cwd'] == pgo_train.ROOT and kw['env']['PYTHONHASHSEED'] == '0' for _, kw in fake.spawned)
    assert fake.max_live == expected_live
