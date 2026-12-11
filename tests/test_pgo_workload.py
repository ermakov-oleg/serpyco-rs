import importlib.util
import itertools
import json
import sys

import pytest
from bench import pgo_workload
from bench.pgo_workload import COVERAGE, FLOOR, Unit, mutations, run_invalid, run_unit, shard, units
from bench.scenarios import load_scenario, scenario_names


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
    return {u.scenario.split(':')[0] for u in units(tier=tier) if ':' in u.scenario}


def test_tier_selection():
    assert _prefixes('scenarios') == set()
    assert _prefixes('coverage') == {'coverage'}
    assert _prefixes('floor') == {'coverage', 'floor'}
    assert units() == units(tier='coverage')


def test_tier_env_and_flag(monkeypatch, capsys):
    monkeypatch.setenv('PGO_TIER', 'floor')
    pgo_workload.main(['--list'])
    assert 'floor:' in capsys.readouterr().out
    pgo_workload.main(['--list', '--tier', 'scenarios'])
    assert ':' not in capsys.readouterr().out.replace('PGO', '')


def test_coverage_loops_run():
    for prefix, loops in (('coverage', COVERAGE), ('floor', FLOOR)):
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


def _nodes(x):
    if isinstance(x, dict):
        return 1 + sum(_nodes(v) for v in x.values())
    if isinstance(x, list):
        return 1 + sum(_nodes(v) for v in x)
    return 1


SCENARIO_PASSES = 500  # stand-in for the Task 13 calibration, which owns the real share bound


def test_coverage_mass_share(monkeypatch):
    """Coverage share of estimated item operations, every cost stubbed at 1.0 per item operation.

    Item operations: coverage loop = items x count per op (as sized by the 50k-100k brief); scenario pass = JSON
    nodes of its documents. Scenario counts are stubbed at SCENARIO_PASSES.
    A sanity check under that stub only; Task 13 owns the real bound with calibrated costs and counts.
    """
    monkeypatch.setattr(pgo_workload, 'COUNTS', dict.fromkeys(pgo_workload.COUNTS, SCENARIO_PASSES))
    scenario = coverage = 0
    for u in units(tier='coverage'):
        if u.scenario.startswith('coverage:'):
            loop = next(c for c in COVERAGE if f'coverage:{c.name}' == u.scenario)
            coverage += pgo_workload.item_count(loop) * u.count
        elif u.op != 'invalid_load':
            sc = load_scenario(u.scenario)
            scenario += u.count * sum(_nodes(json.loads(d)) for d in sc.docs)
    assert coverage / (coverage + scenario) <= 0.03


@pytest.mark.parametrize('exit_codes', [[0, 1], [0, 5]])
def test_train_fails_when_a_shard_fails(monkeypatch, exit_codes):
    from bench import pgo_train

    codes = iter(exit_codes)
    spawned = []

    class FakeProc:
        def __init__(self, argv, **kwargs):
            spawned.append((argv, kwargs))
            self.code = next(codes)

        def wait(self):
            return self.code

    monkeypatch.setenv('PGO_TRAIN_JOBS', '2')
    monkeypatch.setattr(pgo_train.subprocess, 'Popen', FakeProc)
    assert pgo_train.main() == 1
    assert [a for a, _ in spawned] == [
        [sys.executable, '-m', 'bench.pgo_workload', '--shard', f'{i}/2'] for i in range(2)
    ]
    assert all(kw['cwd'] == pgo_train.ROOT for _, kw in spawned)
