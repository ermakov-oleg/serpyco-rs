"""Deterministic PGO training driver over the `train` scenarios (issue #313).

Run: `python -m bench.pgo_workload [--shard i/n] [--list] [--tier scenarios|coverage|floor]`.
"""

import argparse
import copy
import functools
import importlib
import json
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated, Any, Literal, get_args, get_origin, get_type_hints

from serpyco_rs import JSON, MSGPACK, Serializer, ValidationError
from serpyco_rs.metadata import Discriminator

from .scenarios import ALL_OPS, Scenario, load_scenario, scenario_names


INVALID = 'invalid_load'
INVALID_SHARE = 0.02
LOAD_OPS = ('dict_load', 'json_load', 'msgpack_load')
TIERS = ('scenarios', 'coverage', 'floor')

_ANY: Serializer[Any, Any] = Serializer(Any)

# --- op semantics: shared with bench/test_scenarios.py ---


def _prepare_dict_load(sc: Scenario, raw: bytes) -> Any:
    return json.loads(raw)


def _prepare_dict_dump(sc: Scenario, raw: bytes) -> Any:
    return sc.serializer.load(json.loads(raw))


def _prepare_json_dump(sc: Scenario, raw: bytes) -> Any:
    return sc.serializer.load(raw, codec=JSON)


def _prepare_msgpack_dump(sc: Scenario, raw: bytes) -> Any:
    return sc.serializer.load(raw, codec=MSGPACK)


def _identity(sc: Scenario, raw: Any) -> Any:
    return raw


# For the msgpack ops `raw` is already msgpack bytes.
_PREPARE: dict[str, Callable[[Scenario, Any], Any]] = {
    'dict_load': _prepare_dict_load,
    'dict_dump': _prepare_dict_dump,
    'json_load': _identity,
    'json_dump': _prepare_json_dump,
    'msgpack_load': _identity,
    'msgpack_dump': _prepare_msgpack_dump,
    'query_params': _identity,
}


def _call(op: str, sc: Scenario) -> Callable[[Any], Any]:
    ser = sc.serializer
    if op == 'dict_load':
        return ser.load
    if op == 'dict_dump':
        return ser.dump
    if op == 'json_load':
        return lambda p: ser.load(p, codec=JSON)
    if op == 'json_dump':
        return lambda o: ser.dump(o, codec=JSON)
    if op == 'msgpack_load':
        return lambda p: ser.load(p, codec=MSGPACK)
    if op == 'msgpack_dump':
        return lambda o: ser.dump(o, codec=MSGPACK)
    if op == 'query_params':
        return ser.load_query_params
    raise ValueError(f'unknown op {op!r}')


def bound_call(op: str, sc: Scenario, inp: Any) -> Callable[[], Any]:
    """Zero-arg timed callable for the benches: one Python frame around the bare serializer call."""
    ser = sc.serializer
    if op == 'dict_load':
        return lambda: ser.load(inp)
    if op == 'dict_dump':
        return lambda: ser.dump(inp)
    if op == 'json_load':
        return lambda: ser.load(inp, codec=JSON)
    if op == 'json_dump':
        return lambda: ser.dump(inp, codec=JSON)
    if op == 'msgpack_load':
        return lambda: ser.load(inp, codec=MSGPACK)
    if op == 'msgpack_dump':
        return lambda: ser.dump(inp, codec=MSGPACK)
    if op == 'query_params':
        return lambda: ser.load_query_params(inp)
    raise ValueError(f'unknown op {op!r}')


def prepare_input(op: str, sc: Scenario, raw: Any) -> Any:
    """Prepare one input for `op`: `raw` is a JSON document (or a query for `query_params`)."""
    if op.startswith('msgpack_'):
        raw = _ANY.dump(json.loads(raw), codec=MSGPACK)
    return _PREPARE[op](sc, raw)


def _ops_impl(op: str) -> Callable[[Scenario], tuple[list[Any], Callable[[Any], Any]]]:
    def impl(sc: Scenario) -> tuple[list[Any], Callable[[Any], Any]]:
        if op == 'query_params':
            raws: list[Any] = sc.queries
        elif op.startswith('msgpack_'):
            raws = sc.msgpack_docs
        else:
            raws = sc.docs
        if not raws:
            raise ValueError(f'scenario {sc.name!r} has no inputs for op {op!r}')
        return [_PREPARE[op](sc, r) for r in raws], _call(op, sc)

    return impl


OPS_IMPL: dict[str, Callable[[Scenario], tuple[list[Any], Callable[[Any], Any]]]] = {
    op: _ops_impl(op) for op in (*ALL_OPS, 'query_params')
}

# --- units ---


@dataclass(frozen=True)
class Unit:
    scenario: str
    op: str
    count: int


_scenario = functools.lru_cache(maxsize=None)(load_scenario)


def _scenario_ops(name: str) -> tuple[str, ...]:
    return getattr(importlib.import_module(f'bench.scenarios.{name}'), 'OPS', ALL_OPS)


# Repetitions of a full pass over a unit's inputs.
COUNTS: dict[tuple[str, str], int] = {(n, op): 1 for n in scenario_names('train') for op in _scenario_ops(n)}

# Cost of ONE pass over a unit's inputs (invalid_load: one call); missing entries weigh 1.0.
COSTS: dict[tuple[str, str], float] = {}


def units() -> list[Unit]:
    out = []
    for name in scenario_names('train'):
        sc = _scenario(name)
        load_calls = 0
        for op in sc.ops:
            count = COUNTS[(name, op)]
            out.append(Unit(name, op, count))
            if op in LOAD_OPS:
                load_calls += count * len(sc.msgpack_docs if op == 'msgpack_load' else sc.docs)
        if load_calls:
            out.append(Unit(name, INVALID, max(1, round(INVALID_SHARE * load_calls))))
    return out


def shard(units: list[Unit], costs: dict[tuple[str, str], float], i: int, n: int) -> list[Unit]:
    """Longest-processing-time assignment: heaviest unit first onto the lightest shard."""

    def weight(u: Unit) -> float:
        return costs.get((u.scenario, u.op), 1.0) * u.count

    ordered = sorted(units, key=lambda u: (-weight(u), u.scenario, u.op))
    loads = [0.0] * n
    parts: list[list[Unit]] = [[] for _ in range(n)]
    for u in ordered:
        k = loads.index(min(loads))
        parts[k].append(u)
        loads[k] += weight(u)
    return parts[i]


def run_unit(u: Unit) -> None:
    sc = _scenario(u.scenario)
    if u.op == INVALID:
        run_invalid(sc, u.count)
        return
    inputs, fn = OPS_IMPL[u.op](sc)
    for _ in range(u.count):
        for x in inputs:
            fn(x)


# --- invalid input ---


def _discriminators(root: Any) -> set[str]:
    found: set[str] = set()
    seen: set[Any] = set()

    def walk(t: Any) -> None:
        if get_origin(t) is Annotated:
            found.update(m.name for m in t.__metadata__ if isinstance(m, Discriminator))
            walk(t.__origin__)
            return
        origin = get_origin(t) or t
        if origin is Literal:
            return
        for a in get_args(t):
            walk(a)
        if hasattr(origin, '__dataclass_fields__') and origin not in seen:
            seen.add(origin)
            for ft in get_type_hints(origin, include_extras=True).values():
                walk(ft)

    walk(root)
    return found


def _leaves(node: Any, path: tuple = ()) -> Iterator[tuple[tuple, Any]]:
    # Dict keys in document order, first list element only.
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaves(v, (*path, k))
    elif isinstance(node, list):
        if node:
            yield from _leaves(node[0], (*path, 0))
    else:
        yield path, node


def _dicts(node: Any, path: tuple = ()) -> Iterator[tuple[tuple, dict]]:
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _dicts(v, (*path, k))
    elif isinstance(node, list) and node:
        yield from _dicts(node[0], (*path, 0))


def _replaced(doc: Any, path: tuple, value: Any) -> Any:
    doc = copy.deepcopy(doc)
    node = doc
    for p in path[:-1]:
        node = node[p]
    node[path[-1]] = value
    return doc


def _removed(doc: Any, path: tuple, key: str) -> Any:
    doc = copy.deepcopy(doc)
    node = doc
    for p in path:
        node = node[p]
    del node[key]
    return doc


def _encode(path: str, obj: Any) -> Any:
    if path == 'dict':
        return obj
    if path == 'json':
        return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()
    return _ANY.dump(obj, codec=MSGPACK)


def _load_payload(sc: Scenario, path: str, payload: Any) -> Any:
    if path == 'dict':
        return sc.serializer.load(payload)
    return sc.serializer.load(payload, codec=JSON if path == 'json' else MSGPACK)


def _failure(sc: Scenario, path: str, payload: Any) -> str | None:
    try:
        _load_payload(sc, path, payload)
    except ValidationError as e:
        return str(e)
    return None


_WRONG_TYPE: dict[type, tuple[Any, ...]] = {
    str: (0, []),
    bool: ('__wrong__', 0),
    int: ('__wrong__', []),
    float: ('__wrong__', []),
    type(None): ('__wrong__', 0),
}

_MUTATIONS: dict[str, list[tuple[str, Any]]] = {}


def mutations(sc: Scenario) -> list[tuple[str, Any]]:
    """Invalid payloads as (path, payload), path in dict|json|msgpack; each raises on every path it is emitted for."""
    if sc.name in _MUTATIONS:
        return list(_MUTATIONS[sc.name])
    paths = [p for p, op in (('dict', 'dict_load'), ('json', 'json_load'), ('msgpack', 'msgpack_load')) if op in sc.ops]
    if not sc.docs or not paths:
        return []
    doc = json.loads(sc.docs[0])
    discr = _discriminators(importlib.import_module(f'bench.scenarios.{sc.name}').ROOT)
    leaves = list(_leaves(doc))
    by_depth = sorted(leaves, key=lambda kv: -len(kv[0]))
    shallow_first = sorted(leaves, key=lambda kv: len(kv[0]))

    def accept(candidate: Any, needle: str | None) -> bool:
        msgs = [_failure(sc, p, _encode(p, candidate)) for p in paths]
        return all(m is not None for m in msgs) and (needle is None or needle in msgs[0])  # type: ignore[operator]

    def first(candidates: Iterator[Any], needle: str | None) -> Any:
        for c in candidates:
            if accept(c, needle):
                return c
        return None

    def wrong_type() -> Iterator[Any]:
        for path, v in by_depth:
            if path:
                for repl in _WRONG_TYPE[type(v)]:
                    yield _replaced(doc, path, repl)

    def missing() -> Iterator[Any]:
        for path, d in sorted(_dicts(doc), key=lambda kv: len(kv[0])):
            for key in d:
                yield _removed(doc, path, key)

    def unknown_enum() -> Iterator[Any]:
        for path, v in leaves:
            if isinstance(v, str) and path and path[-1] not in discr:
                yield _replaced(doc, path, '__unknown__')

    def wrong_discriminator() -> Iterator[Any]:
        for path, v in shallow_first:
            if isinstance(v, str) and path and path[-1] in discr:
                yield _replaced(doc, path, '__unknown__')

    out: list[tuple[str, Any]] = []
    for gen, needle in (
        (wrong_type, 'is not of type'),
        (missing, 'required'),
        (unknown_enum, 'is not one of'),
        (wrong_discriminator, None),
    ):
        found = first(gen(), needle)
        if found is not None:
            out.extend((p, _encode(p, found)) for p in paths)
    _MUTATIONS[sc.name] = out
    return list(out)


def run_invalid(sc: Scenario, calls: int) -> None:
    muts = mutations(sc)
    if not muts:
        raise ValueError(f'scenario {sc.name!r} has no invalid mutations')
    for i in range(calls):
        path, payload = muts[i % len(muts)]
        try:
            _load_payload(sc, path, payload)
        except ValidationError:
            continue
        raise AssertionError(f'{sc.name}: {path} mutation loaded successfully')


# --- CLI ---


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m bench.pgo_workload')
    parser.add_argument('--shard', default='0/1', metavar='i/n')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--tier', choices=TIERS, default='coverage', help='accepted; tiers are added later')
    args = parser.parse_args(argv)
    i, n = (int(x) for x in args.shard.split('/'))
    if not 0 <= i < n:
        parser.error('--shard must be i/n with 0 <= i < n')
    selected = shard(units(), COSTS, i, n)
    for u in selected:
        if args.list:
            print(f'{u.scenario} {u.op} count={u.count} cost={COSTS.get((u.scenario, u.op), 1.0) * u.count}')  # noqa: T201
        else:
            run_unit(u)
    return 0


if __name__ == '__main__':
    sys.exit(main())
