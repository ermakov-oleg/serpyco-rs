import functools
import importlib
import json
from typing import Any

import pytest
from serpyco_rs import JSON, MSGPACK, Serializer

from .scenarios import ALL_OPS, SCENARIOS, Scenario, load_scenario


MAX_DOC_BYTES = 20 * 1024

_ANY: Serializer[Any, Any] = Serializer(Any)

_load_scenario = functools.lru_cache(maxsize=None)(load_scenario)


def _compact(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()


def _capped_doc(docs: list[bytes]) -> bytes:
    fitting = [d for d in docs if len(d) <= MAX_DOC_BYTES]
    if fitting:
        return max(fitting, key=len)
    root = json.loads(docs[0])
    if not isinstance(root, list):
        return min(docs, key=len)
    n = len(root)
    while n > 1 and len(_compact(root[:n])) > MAX_DOC_BYTES:
        n //= 2
    # Halving may overshoot downward; grow back while it still fits.
    while n < len(root) and len(_compact(root[: n + 1])) <= MAX_DOC_BYTES:
        n += 1
    return _compact(root[:n])


def _prepare(sc: Scenario, op: str):
    ser = sc.serializer
    if op == 'query_params':
        queries = sc.queries

        def load_all():
            for q in queries:
                ser.load_query_params(q)

        return load_all
    doc = _capped_doc(sc.docs)
    if op == 'dict_load':
        data = json.loads(doc)
        return lambda: ser.load(data)
    if op == 'dict_dump':
        obj = ser.load(json.loads(doc))
        return lambda: ser.dump(obj)
    if op == 'json_load':
        return lambda: ser.load(doc, codec=JSON)
    if op == 'json_dump':
        obj = ser.load(doc, codec=JSON)
        return lambda: ser.dump(obj, codec=JSON)
    if op in ('msgpack_load', 'msgpack_dump'):
        msgpack_doc = _ANY.dump(json.loads(doc), codec=MSGPACK)
        if op == 'msgpack_load':
            return lambda: ser.load(msgpack_doc, codec=MSGPACK)
        obj = ser.load(msgpack_doc, codec=MSGPACK)
        return lambda: ser.dump(obj, codec=MSGPACK)
    raise ValueError(f'unknown op {op!r}')


def _params():
    for name, kind in SCENARIOS.items():
        marks = [pytest.mark.scenario]
        if kind == 'final':
            marks.append(pytest.mark.final_holdout)
        ops = getattr(importlib.import_module(f'bench.scenarios.{name}'), 'OPS', ALL_OPS)
        for op in ops:
            yield pytest.param(name, op, id=f'{name}-{op}', marks=marks)


@pytest.mark.parametrize(('scenario', 'op'), list(_params()))
def test_scenario(benchmark, scenario, op):
    benchmark.group = f'scenario {op}'
    benchmark(_prepare(_load_scenario(scenario), op))
