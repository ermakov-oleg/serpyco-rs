import itertools

import pytest
from bench import pgo_workload
from bench.pgo_workload import Unit, mutations, run_invalid, run_unit, shard, units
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
