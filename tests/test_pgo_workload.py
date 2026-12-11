import itertools
import json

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
    for loop in (*COVERAGE, *FLOOR):
        for op in loop.ops:
            prefix = 'coverage' if loop in COVERAGE else 'floor'
            run_unit(Unit(f'{prefix}:{loop.name}', op, 1))


def test_never_loop_is_load_only_and_expects_errors():
    loop = next(c for c in COVERAGE if c.name == 'never')
    assert loop.expect_error
    assert set(loop.ops) <= {'dict_load', 'json_load', 'msgpack_load'}


def test_coverage_loop_names_unique_and_deterministic():
    names = [c.name for c in COVERAGE]
    assert len(names) == len(set(names))
    assert [c.value for c in COVERAGE] == [c.value for c in COVERAGE]


def _nodes(x):
    if isinstance(x, dict):
        return 1 + sum(_nodes(v) for v in x.values())
    if isinstance(x, list):
        return 1 + sum(_nodes(v) for v in x)
    return 1


def test_coverage_mass_share(monkeypatch):
    """Coverage share of estimated item operations, every cost stubbed at 1.0 per item operation.

    Item operations: coverage loop = items x count per op (as sized by the 50k-100k brief); scenario pass = JSON
    nodes of its documents. Scenario counts are stubbed at 500 passes, a stand-in for the Task 13 calibration.
    """
    monkeypatch.setattr(pgo_workload, 'COUNTS', dict.fromkeys(pgo_workload.COUNTS, 500))
    scenario = coverage = 0
    for u in units(tier='coverage'):
        if u.scenario.startswith('coverage:'):
            loop = next(c for c in COVERAGE if f'coverage:{c.name}' == u.scenario)
            coverage += pgo_workload.item_count(loop) * u.count
        elif u.op != 'invalid_load':
            sc = load_scenario(u.scenario)
            scenario += u.count * sum(_nodes(json.loads(d)) for d in sc.docs)
    assert coverage / (coverage + scenario) <= 0.03
