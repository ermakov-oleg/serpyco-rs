"""Deterministic PGO training driver over the `train` scenarios (issue #313).

Run: `python -m bench.pgo_workload [--shard i/n] [--list] [--tier scenarios|coverage|floor]`.
"""

import argparse
import copy
import functools
import importlib
import json
import math
import os
import statistics
import sys
import time as _time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import time
from typing import Annotated, Any, Literal, get_args, get_origin, get_type_hints

from serpyco_rs import JSON, MSGPACK, Serializer, ValidationError
from serpyco_rs.metadata import (
    CustomEncoder,
    Discriminator,
    Flatten,
    Max,
    MaxLength,
    Min,
    MinLength,
    Pattern,
    post_load,
)
from typing_extensions import Never, TypedDict  # serpyco_rs runtime dependency; typing.Never is 3.11+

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


# Frozen by `python -m bench.pgo_workload --calibrate --costs-from wall --budget 30` (mix `start`).
# Repetitions of a full pass over a unit's inputs.
COUNTS: dict[tuple[str, str], int] = {
    ('adaptive_cards', 'dict_dump'): 2724,
    ('adaptive_cards', 'dict_load'): 2837,
    ('adaptive_cards', 'json_dump'): 1951,
    ('adaptive_cards', 'json_load'): 1956,
    ('adaptive_cards', 'msgpack_dump'): 1007,
    ('adaptive_cards', 'msgpack_load'): 1316,
    ('github_rest_issues', 'dict_dump'): 1545,
    ('github_rest_issues', 'dict_load'): 2010,
    ('github_rest_issues', 'json_dump'): 1505,
    ('github_rest_issues', 'json_load'): 863,
    ('github_rest_issues', 'msgpack_dump'): 871,
    ('github_rest_issues', 'msgpack_load'): 579,
    ('github_rest_pulls', 'dict_dump'): 527,
    ('github_rest_pulls', 'dict_load'): 579,
    ('github_rest_pulls', 'json_dump'): 472,
    ('github_rest_pulls', 'json_load'): 266,
    ('github_rest_pulls', 'msgpack_dump'): 300,
    ('github_rest_pulls', 'msgpack_load'): 173,
    ('github_rest_repo', 'dict_dump'): 16293,
    ('github_rest_repo', 'dict_load'): 15565,
    ('github_rest_repo', 'json_dump'): 14106,
    ('github_rest_repo', 'json_load'): 8260,
    ('github_rest_repo', 'msgpack_dump'): 8484,
    ('github_rest_repo', 'msgpack_load'): 5298,
    ('github_webhooks_issues', 'dict_dump'): 2939,
    ('github_webhooks_issues', 'dict_load'): 3378,
    ('github_webhooks_issues', 'json_dump'): 1134,
    ('github_webhooks_issues', 'json_load'): 1166,
    ('github_webhooks_issues', 'msgpack_dump'): 652,
    ('github_webhooks_issues', 'msgpack_load'): 896,
    ('github_webhooks_pull_request', 'dict_dump'): 1648,
    ('github_webhooks_pull_request', 'dict_load'): 1822,
    ('github_webhooks_pull_request', 'json_dump'): 621,
    ('github_webhooks_pull_request', 'json_load'): 616,
    ('github_webhooks_pull_request', 'msgpack_dump'): 356,
    ('github_webhooks_pull_request', 'msgpack_load'): 485,
    ('github_webhooks_push', 'dict_dump'): 30854,
    ('github_webhooks_push', 'dict_load'): 33714,
    ('github_webhooks_push', 'json_dump'): 24923,
    ('github_webhooks_push', 'json_load'): 13775,
    ('github_webhooks_push', 'msgpack_dump'): 15575,
    ('github_webhooks_push', 'msgpack_load'): 9496,
    ('listing_search', 'dict_dump'): 1906,
    ('listing_search', 'dict_load'): 1591,
    ('listing_search', 'json_dump'): 1715,
    ('listing_search', 'json_load'): 525,
    ('listing_search', 'msgpack_dump'): 983,
    ('listing_search', 'msgpack_load'): 418,
    ('openalex_works', 'dict_dump'): 3385,
    ('openalex_works', 'dict_load'): 3392,
    ('openalex_works', 'json_dump'): 3609,
    ('openalex_works', 'json_load'): 1484,
    ('openalex_works', 'msgpack_dump'): 1872,
    ('openalex_works', 'msgpack_load'): 968,
    ('search_query_params', 'query_params'): 40617,
    ('stripe', 'dict_dump'): 2320,
    ('stripe', 'dict_load'): 3136,
    ('stripe', 'json_dump'): 1390,
    ('stripe', 'json_load'): 1087,
    ('stripe', 'msgpack_dump'): 750,
    ('stripe', 'msgpack_load'): 907,
}

# Cost of ONE pass over a unit's inputs in seconds (invalid_load: one call; coverage and floor loops: one call).
COSTS: dict[tuple[str, str], float] = {
    ('adaptive_cards', 'dict_dump'): 1.652e-04,
    ('adaptive_cards', 'dict_load'): 1.586e-04,
    ('adaptive_cards', 'invalid_load'): 3.144e-06,
    ('adaptive_cards', 'json_dump'): 2.306e-04,
    ('adaptive_cards', 'json_load'): 2.301e-04,
    ('adaptive_cards', 'msgpack_dump'): 2.234e-04,
    ('adaptive_cards', 'msgpack_load'): 1.710e-04,
    ('coverage:any', 'dict_dump'): 6.933e-07,
    ('coverage:any', 'dict_load'): 7.094e-07,
    ('coverage:any', 'json_dump'): 2.625e-06,
    ('coverage:any', 'json_load'): 4.696e-06,
    ('coverage:any', 'msgpack_dump'): 1.762e-06,
    ('coverage:any', 'msgpack_load'): 3.401e-06,
    ('coverage:bool', 'dict_dump'): 1.292e-07,
    ('coverage:bool', 'dict_load'): 1.863e-07,
    ('coverage:bool', 'json_dump'): 2.861e-07,
    ('coverage:bool', 'json_load'): 5.017e-07,
    ('coverage:bool', 'msgpack_dump'): 1.709e-07,
    ('coverage:bool', 'msgpack_load'): 2.505e-07,
    ('coverage:bounded_float', 'dict_dump'): 1.929e-07,
    ('coverage:bounded_float', 'dict_load'): 2.630e-07,
    ('coverage:bounded_float', 'json_dump'): 1.588e-06,
    ('coverage:bounded_float', 'json_load'): 1.323e-06,
    ('coverage:bounded_float', 'msgpack_dump'): 2.850e-07,
    ('coverage:bounded_float', 'msgpack_load'): 5.557e-07,
    ('coverage:bounded_int', 'dict_dump'): 1.873e-07,
    ('coverage:bounded_int', 'dict_load'): 2.990e-07,
    ('coverage:bounded_int', 'json_dump'): 4.717e-07,
    ('coverage:bounded_int', 'json_load'): 8.780e-07,
    ('coverage:bounded_int', 'msgpack_dump'): 4.075e-07,
    ('coverage:bounded_int', 'msgpack_load'): 5.655e-07,
    ('coverage:bytes', 'dict_dump'): 1.816e-07,
    ('coverage:bytes', 'dict_load'): 1.998e-07,
    ('coverage:bytes', 'msgpack_dump'): 4.862e-07,
    ('coverage:bytes', 'msgpack_load'): 7.554e-07,
    ('coverage:checked_array', 'dict_dump'): 1.293e-06,
    ('coverage:checked_array', 'dict_load'): 1.598e-06,
    ('coverage:checked_array', 'json_dump'): 1.896e-06,
    ('coverage:checked_array', 'json_load'): 4.243e-06,
    ('coverage:checked_array', 'msgpack_dump'): 1.913e-06,
    ('coverage:checked_array', 'msgpack_load'): 3.097e-06,
    ('coverage:checked_dict', 'dict_dump'): 2.246e-06,
    ('coverage:checked_dict', 'dict_load'): 2.610e-06,
    ('coverage:checked_dict', 'json_dump'): 3.206e-06,
    ('coverage:checked_dict', 'json_load'): 6.528e-06,
    ('coverage:checked_dict', 'msgpack_dump'): 2.666e-06,
    ('coverage:checked_dict', 'msgpack_load'): 5.070e-06,
    ('coverage:checked_string', 'dict_dump'): 1.921e-07,
    ('coverage:checked_string', 'dict_load'): 3.405e-07,
    ('coverage:checked_string', 'json_dump'): 6.156e-07,
    ('coverage:checked_string', 'json_load'): 1.223e-06,
    ('coverage:checked_string', 'msgpack_dump'): 4.726e-07,
    ('coverage:checked_string', 'msgpack_load'): 1.011e-06,
    ('coverage:custom_encoder', 'dict_dump'): 9.137e-07,
    ('coverage:custom_encoder', 'dict_load'): 8.991e-07,
    ('coverage:custom_encoder', 'json_dump'): 1.825e-06,
    ('coverage:custom_encoder', 'json_load'): 2.140e-06,
    ('coverage:custom_encoder', 'msgpack_dump'): 1.812e-06,
    ('coverage:custom_encoder', 'msgpack_load'): 1.830e-06,
    ('coverage:flatten_dict', 'dict_dump'): 5.488e-06,
    ('coverage:flatten_dict', 'dict_load'): 7.845e-06,
    ('coverage:flatten_dict', 'json_dump'): 1.327e-05,
    ('coverage:flatten_dict', 'json_load'): 2.219e-05,
    ('coverage:flatten_dict', 'msgpack_dump'): 1.248e-05,
    ('coverage:flatten_dict', 'msgpack_load'): 1.818e-05,
    ('coverage:flatten_struct', 'dict_dump'): 6.147e-06,
    ('coverage:flatten_struct', 'dict_load'): 5.690e-06,
    ('coverage:flatten_struct', 'json_dump'): 1.248e-05,
    ('coverage:flatten_struct', 'json_load'): 1.745e-05,
    ('coverage:flatten_struct', 'msgpack_dump'): 1.152e-05,
    ('coverage:flatten_struct', 'msgpack_load'): 1.439e-05,
    ('coverage:literal', 'dict_dump'): 3.140e-07,
    ('coverage:literal', 'dict_load'): 4.320e-07,
    ('coverage:literal', 'json_dump'): 6.443e-07,
    ('coverage:literal', 'json_load'): 8.763e-07,
    ('coverage:literal', 'msgpack_dump'): 5.651e-07,
    ('coverage:literal', 'msgpack_load'): 6.137e-07,
    ('coverage:never', 'dict_dump'): 4.326e-07,
    ('coverage:never', 'dict_load'): 5.144e-07,
    ('coverage:never', 'json_dump'): 4.248e-07,
    ('coverage:never', 'json_load'): 4.579e-07,
    ('coverage:never', 'msgpack_dump'): 4.257e-07,
    ('coverage:never', 'msgpack_load'): 4.865e-07,
    ('coverage:none', 'dict_dump'): 1.525e-07,
    ('coverage:none', 'dict_load'): 1.717e-07,
    ('coverage:none', 'json_dump'): 2.165e-07,
    ('coverage:none', 'json_load'): 4.348e-07,
    ('coverage:none', 'msgpack_dump'): 2.171e-07,
    ('coverage:none', 'msgpack_load'): 2.812e-07,
    ('coverage:pattern', 'dict_dump'): 1.974e-07,
    ('coverage:pattern', 'dict_load'): 2.554e-06,
    ('coverage:pattern', 'json_dump'): 6.339e-07,
    ('coverage:pattern', 'json_load'): 3.673e-06,
    ('coverage:pattern', 'msgpack_dump'): 5.130e-07,
    ('coverage:pattern', 'msgpack_load'): 3.352e-06,
    ('coverage:post_load', 'dict_dump'): 1.872e-07,
    ('coverage:post_load', 'dict_load'): 5.288e-07,
    ('coverage:post_load', 'json_dump'): 6.355e-07,
    ('coverage:post_load', 'json_load'): 1.515e-06,
    ('coverage:post_load', 'msgpack_dump'): 4.900e-07,
    ('coverage:post_load', 'msgpack_load'): 1.241e-06,
    ('coverage:root_bool', 'dict_dump'): 5.751e-08,
    ('coverage:root_bool', 'dict_load'): 5.775e-08,
    ('coverage:root_bool', 'json_dump'): 8.553e-08,
    ('coverage:root_bool', 'json_load'): 6.825e-08,
    ('coverage:root_bool', 'msgpack_dump'): 7.613e-08,
    ('coverage:root_bool', 'msgpack_load'): 6.712e-08,
    ('coverage:root_float', 'dict_dump'): 5.840e-08,
    ('coverage:root_float', 'dict_load'): 5.942e-08,
    ('coverage:root_float', 'json_dump'): 1.125e-07,
    ('coverage:root_float', 'json_load'): 8.123e-08,
    ('coverage:root_float', 'msgpack_dump'): 8.232e-08,
    ('coverage:root_float', 'msgpack_load'): 7.196e-08,
    ('coverage:root_int', 'dict_dump'): 5.850e-08,
    ('coverage:root_int', 'dict_load'): 5.991e-08,
    ('coverage:root_int', 'json_dump'): 8.662e-08,
    ('coverage:root_int', 'json_load'): 7.491e-08,
    ('coverage:root_int', 'msgpack_dump'): 8.540e-08,
    ('coverage:root_int', 'msgpack_load'): 7.221e-08,
    ('coverage:root_none', 'dict_dump'): 5.815e-08,
    ('coverage:root_none', 'dict_load'): 5.658e-08,
    ('coverage:root_none', 'json_dump'): 8.585e-08,
    ('coverage:root_none', 'json_load'): 6.896e-08,
    ('coverage:root_none', 'msgpack_dump'): 7.477e-08,
    ('coverage:root_none', 'msgpack_load'): 6.608e-08,
    ('coverage:root_str', 'dict_dump'): 5.803e-08,
    ('coverage:root_str', 'dict_load'): 5.947e-08,
    ('coverage:root_str', 'json_dump'): 9.150e-08,
    ('coverage:root_str', 'json_load'): 8.099e-08,
    ('coverage:root_str', 'msgpack_dump'): 8.887e-08,
    ('coverage:root_str', 'msgpack_load'): 7.859e-08,
    ('coverage:time', 'dict_dump'): 2.153e-06,
    ('coverage:time', 'dict_load'): 1.004e-06,
    ('coverage:time', 'json_dump'): 1.941e-06,
    ('coverage:time', 'json_load'): 1.381e-06,
    ('coverage:time', 'msgpack_dump'): 1.808e-06,
    ('coverage:time', 'msgpack_load'): 1.167e-06,
    ('coverage:tuple', 'dict_dump'): 2.636e-06,
    ('coverage:tuple', 'dict_load'): 3.475e-06,
    ('coverage:tuple', 'json_dump'): 4.186e-06,
    ('coverage:tuple', 'json_load'): 7.176e-06,
    ('coverage:tuple', 'msgpack_dump'): 2.536e-06,
    ('coverage:tuple', 'msgpack_load'): 5.383e-06,
    ('coverage:typed_dict', 'dict_dump'): 1.813e-06,
    ('coverage:typed_dict', 'dict_load'): 1.852e-06,
    ('coverage:typed_dict', 'json_dump'): 2.007e-06,
    ('coverage:typed_dict', 'json_load'): 4.023e-06,
    ('coverage:typed_dict', 'msgpack_dump'): 1.691e-06,
    ('coverage:typed_dict', 'msgpack_load'): 3.199e-06,
    ('coverage:uuid', 'dict_dump'): 1.043e-05,
    ('coverage:uuid', 'dict_load'): 1.749e-05,
    ('coverage:uuid', 'json_dump'): 1.115e-05,
    ('coverage:uuid', 'json_load'): 1.918e-05,
    ('coverage:uuid', 'msgpack_dump'): 1.091e-05,
    ('coverage:uuid', 'msgpack_load'): 1.901e-05,
    ('floor:dict_constrained', 'dict_dump'): 1.313e-05,
    ('floor:dict_constrained', 'dict_load'): 1.550e-05,
    ('floor:dict_constrained', 'json_dump'): 1.710e-05,
    ('floor:dict_constrained', 'json_load'): 5.026e-05,
    ('floor:dict_constrained', 'msgpack_dump'): 1.386e-05,
    ('floor:dict_constrained', 'msgpack_load'): 3.686e-05,
    ('floor:flatten_dict', 'dict_dump'): 1.797e-07,
    ('floor:flatten_dict', 'dict_load'): 2.269e-07,
    ('floor:flatten_dict', 'json_dump'): 3.619e-07,
    ('floor:flatten_dict', 'json_load'): 5.369e-07,
    ('floor:flatten_dict', 'msgpack_dump'): 3.671e-07,
    ('floor:flatten_dict', 'msgpack_load'): 4.476e-07,
    ('floor:flatten_dict_typeddict', 'dict_dump'): 1.805e-07,
    ('floor:flatten_dict_typeddict', 'dict_load'): 2.173e-07,
    ('floor:flatten_dict_typeddict', 'json_dump'): 3.600e-07,
    ('floor:flatten_dict_typeddict', 'json_load'): 5.195e-07,
    ('floor:flatten_dict_typeddict', 'msgpack_dump'): 3.399e-07,
    ('floor:flatten_dict_typeddict', 'msgpack_load'): 4.267e-07,
    ('floor:flatten_struct', 'dict_dump'): 1.737e-07,
    ('floor:flatten_struct', 'dict_load'): 1.799e-07,
    ('floor:flatten_struct', 'json_dump'): 3.502e-07,
    ('floor:flatten_struct', 'json_load'): 4.508e-07,
    ('floor:flatten_struct', 'msgpack_dump'): 3.198e-07,
    ('floor:flatten_struct', 'msgpack_load'): 3.895e-07,
    ('floor:flatten_struct_typeddict', 'dict_dump'): 1.664e-07,
    ('floor:flatten_struct_typeddict', 'dict_load'): 1.443e-07,
    ('floor:flatten_struct_typeddict', 'json_dump'): 3.374e-07,
    ('floor:flatten_struct_typeddict', 'json_load'): 4.060e-07,
    ('floor:flatten_struct_typeddict', 'msgpack_dump'): 3.121e-07,
    ('floor:flatten_struct_typeddict', 'msgpack_load'): 3.356e-07,
    ('floor:list_literal', 'dict_dump'): 7.308e-06,
    ('floor:list_literal', 'dict_load'): 7.433e-06,
    ('floor:list_literal', 'json_dump'): 1.281e-05,
    ('floor:list_literal', 'json_load'): 1.542e-05,
    ('floor:list_literal', 'msgpack_dump'): 1.160e-05,
    ('floor:list_literal', 'msgpack_load'): 1.150e-05,
    ('floor:list_str_constrained', 'dict_dump'): 2.440e-06,
    ('floor:list_str_constrained', 'dict_load'): 5.547e-06,
    ('floor:list_str_constrained', 'json_dump'): 9.170e-06,
    ('floor:list_str_constrained', 'json_load'): 2.066e-05,
    ('floor:list_str_constrained', 'msgpack_dump'): 6.506e-06,
    ('floor:list_str_constrained', 'msgpack_load'): 1.631e-05,
    ('floor:list_str_pattern', 'dict_dump'): 5.209e-06,
    ('floor:list_str_pattern', 'dict_load'): 5.493e-05,
    ('floor:list_str_pattern', 'json_dump'): 9.317e-06,
    ('floor:list_str_pattern', 'json_load'): 7.127e-05,
    ('floor:list_str_pattern', 'msgpack_dump'): 6.566e-06,
    ('floor:list_str_pattern', 'msgpack_load'): 6.700e-05,
    ('floor:tuple_simple_types', 'dict_dump'): 7.798e-08,
    ('floor:tuple_simple_types', 'dict_load'): 8.259e-08,
    ('floor:tuple_simple_types', 'json_dump'): 1.188e-07,
    ('floor:tuple_simple_types', 'json_load'): 1.290e-07,
    ('floor:tuple_simple_types', 'msgpack_dump'): 1.058e-07,
    ('floor:tuple_simple_types', 'msgpack_load'): 1.169e-07,
    ('github_rest_issues', 'dict_dump'): 3.156e-04,
    ('github_rest_issues', 'dict_load'): 2.425e-04,
    ('github_rest_issues', 'invalid_load'): 2.307e-06,
    ('github_rest_issues', 'json_dump'): 3.239e-04,
    ('github_rest_issues', 'json_load'): 5.647e-04,
    ('github_rest_issues', 'msgpack_dump'): 2.798e-04,
    ('github_rest_issues', 'msgpack_load'): 4.208e-04,
    ('github_rest_pulls', 'dict_dump'): 9.249e-04,
    ('github_rest_pulls', 'dict_load'): 8.415e-04,
    ('github_rest_pulls', 'invalid_load'): 7.160e-06,
    ('github_rest_pulls', 'json_dump'): 1.033e-03,
    ('github_rest_pulls', 'json_load'): 1.831e-03,
    ('github_rest_pulls', 'msgpack_dump'): 8.119e-04,
    ('github_rest_pulls', 'msgpack_load'): 1.411e-03,
    ('github_rest_repo', 'dict_dump'): 2.992e-05,
    ('github_rest_repo', 'dict_load'): 3.132e-05,
    ('github_rest_repo', 'invalid_load'): 9.609e-06,
    ('github_rest_repo', 'json_dump'): 3.456e-05,
    ('github_rest_repo', 'json_load'): 5.902e-05,
    ('github_rest_repo', 'msgpack_dump'): 2.873e-05,
    ('github_rest_repo', 'msgpack_load'): 4.601e-05,
    ('github_webhooks_issues', 'dict_dump'): 1.531e-04,
    ('github_webhooks_issues', 'dict_load'): 1.332e-04,
    ('github_webhooks_issues', 'invalid_load'): 5.578e-06,
    ('github_webhooks_issues', 'json_dump'): 3.968e-04,
    ('github_webhooks_issues', 'json_load'): 3.860e-04,
    ('github_webhooks_issues', 'msgpack_dump'): 3.452e-04,
    ('github_webhooks_issues', 'msgpack_load'): 2.510e-04,
    ('github_webhooks_pull_request', 'dict_dump'): 2.730e-04,
    ('github_webhooks_pull_request', 'dict_load'): 2.470e-04,
    ('github_webhooks_pull_request', 'invalid_load'): 9.830e-06,
    ('github_webhooks_pull_request', 'json_dump'): 7.247e-04,
    ('github_webhooks_pull_request', 'json_load'): 7.307e-04,
    ('github_webhooks_pull_request', 'msgpack_dump'): 6.326e-04,
    ('github_webhooks_pull_request', 'msgpack_load'): 4.641e-04,
    ('github_webhooks_push', 'dict_dump'): 1.580e-05,
    ('github_webhooks_push', 'dict_load'): 1.446e-05,
    ('github_webhooks_push', 'invalid_load'): 2.514e-06,
    ('github_webhooks_push', 'json_dump'): 1.956e-05,
    ('github_webhooks_push', 'json_load'): 3.539e-05,
    ('github_webhooks_push', 'msgpack_dump'): 1.565e-05,
    ('github_webhooks_push', 'msgpack_load'): 2.567e-05,
    ('listing_search', 'dict_dump'): 6.395e-04,
    ('listing_search', 'dict_load'): 7.658e-04,
    ('listing_search', 'invalid_load'): 2.653e-06,
    ('listing_search', 'json_dump'): 7.106e-04,
    ('listing_search', 'json_load'): 2.323e-03,
    ('listing_search', 'msgpack_dump'): 6.199e-04,
    ('listing_search', 'msgpack_load'): 1.459e-03,
    ('openalex_works', 'dict_dump'): 2.160e-04,
    ('openalex_works', 'dict_load'): 2.156e-04,
    ('openalex_works', 'invalid_load'): 2.668e-05,
    ('openalex_works', 'json_dump'): 2.026e-04,
    ('openalex_works', 'json_load'): 4.926e-04,
    ('openalex_works', 'msgpack_dump'): 1.953e-04,
    ('openalex_works', 'msgpack_load'): 3.776e-04,
    ('search_query_params', 'query_params'): 3.693e-05,
    ('stripe', 'dict_dump'): 1.940e-04,
    ('stripe', 'dict_load'): 1.435e-04,
    ('stripe', 'invalid_load'): 8.731e-06,
    ('stripe', 'json_dump'): 3.238e-04,
    ('stripe', 'json_load'): 4.141e-04,
    ('stripe', 'msgpack_dump'): 3.000e-04,
    ('stripe', 'msgpack_load'): 2.480e-04,
}


def load_calls(sc: Scenario, counts: dict[tuple[str, str], int]) -> int:
    return sum(
        counts[(sc.name, op)] * len(sc.msgpack_docs if op == 'msgpack_load' else sc.docs)
        for op in sc.ops
        if op in LOAD_OPS
    )


def invalid_calls(sc: Scenario, counts: dict[tuple[str, str], int]) -> int:
    calls = load_calls(sc, counts)
    return max(1, round(INVALID_SHARE * calls)) if calls else 0


def units(tier: str = 'coverage') -> list[Unit]:
    if tier not in TIERS:
        raise ValueError(f'unknown tier {tier!r}')
    out = []
    for name in scenario_names('train'):
        sc = _scenario(name)
        for op in sc.ops:
            out.append(Unit(name, op, COUNTS[(name, op)]))
        if calls := invalid_calls(sc, COUNTS):
            out.append(Unit(name, INVALID, calls))
    for prefix, loops, min_tier in (('coverage', COVERAGE, 1), ('floor', FLOOR, 2)):
        if TIERS.index(tier) >= min_tier:
            out.extend(Unit(f'{prefix}:{c.name}', op, c.count) for c in loops for op in c.ops)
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
    if u.scenario.startswith(_LOOP_PREFIXES):
        _run_loop(u)
        return
    sc = _scenario(u.scenario)
    if u.op == INVALID:
        run_invalid(sc, u.count)
        return
    inputs, fn = OPS_IMPL[u.op](sc)
    for _ in range(u.count):
        for x in inputs:
            fn(x)


# --- coverage and floor loops ---


@dataclass(frozen=True)
class CoverageLoop:
    """One serializer exercised over one `value` (valid for dump) with `count` passes per op.

    `items` is the item operations per call (default: len of a list/dict value); `expect_error` marks a load-only
    loop whose `value` must fail with `ValidationError` on every call, load and dump alike.
    """

    name: str
    serializer_factory: Callable[[], Serializer]
    value: Any
    ops: tuple[str, ...]
    count: int
    items: int | None = None
    expect_error: bool = False


def item_count(loop: CoverageLoop) -> int:
    return loop.items if loop.items is not None else len(loop.value)


@dataclass
class _Tup:
    t: tuple[int, str, float, bool]


class _TD(TypedDict):
    foo: int
    bar: str


@dataclass
class _Address:
    street: str
    city: str
    country: str


@dataclass
class _FlatStruct:
    name: str
    age: int
    address: Annotated[_Address, Flatten]


@dataclass
class _FlatDict:
    name: str
    age: int
    metadata: Annotated[dict[str, Any], Flatten]


class _AddressTD(TypedDict):
    street: str
    city: str
    country: str


class _FlatStructTD(TypedDict):
    name: str
    age: int
    address: Annotated[_AddressTD, Flatten]


class _FlatDictTD(TypedDict):
    name: str
    age: int
    metadata: Annotated[dict[str, Any], Flatten]


def _flat_struct(i: int) -> _FlatStruct:
    return _FlatStruct(f'name-{i}', 20 + i, _Address(f'{i} Main St', 'New York', 'USA'))


def _flat_dict(i: int) -> _FlatDict:
    return _FlatDict(
        f'name-{i}', 20 + i, {'department': 'Engineering', 'level': 'Senior', 'projects': ['Project A', 'Project B']}
    )


_STRINGS_50 = [f'string-number-{i}' for i in range(50)]
_ALL_OPS = ('dict_load', 'dict_dump', 'json_load', 'json_dump', 'msgpack_load', 'msgpack_dump')
_MSGPACK_ONLY = ('msgpack_load', 'msgpack_dump')


def _loop(name: str, factory: Callable[[], Serializer], value: Any, count: int, **kw: Any) -> CoverageLoop:
    return CoverageLoop(name, factory, value, kw.pop('ops', _ALL_OPS), count, **kw)


# count x items = 50k item operations per op (never: error construction dominates, so fewer calls).
COVERAGE: list[CoverageLoop] = [
    _loop('pattern', lambda: Serializer(list[Annotated[str, Pattern(r'^string-number-\d+$')]]), _STRINGS_50, 1000),
    _loop('post_load', lambda: Serializer(list[Annotated[str, post_load(str.strip)]]), _STRINGS_50, 1000),
    _loop(
        'tuple',
        lambda: Serializer(list[_Tup]),
        [_Tup((i, f'str-{i}', i + 0.5, i % 2 == 0)) for i in range(50)],
        1000,
    ),
    _loop('literal', lambda: Serializer(list[Literal['a', 'b', 'c']]), ['a', 'b', 'c'] * 16 + ['a', 'b'], 1000),
    _loop('bool', lambda: Serializer(list[bool]), [i % 3 == 0 for i in range(50)], 1000),
    _loop('none', lambda: Serializer(list[type(None)]), [None] * 50, 1000),
    # Root scalars run the standalone leaf bodies; inside containers they are inlined into the container's loop.
    _loop('root_bool', lambda: Serializer(bool), True, 20_000, items=1),
    _loop('root_int', lambda: Serializer(int), 12345, 20_000, items=1),
    _loop('root_float', lambda: Serializer(float), 1.5, 20_000, items=1),
    _loop('root_str', lambda: Serializer(str), 'string-number-7', 20_000, items=1),
    _loop('root_none', lambda: Serializer(type(None)), None, 20_000, items=1),
    _loop('typed_dict', lambda: Serializer(list[_TD]), [_TD(foo=i, bar=f'bar-{i}') for i in range(50)], 1000),
    _loop('flatten_struct', lambda: Serializer(list[_FlatStruct]), [_flat_struct(i) for i in range(50)], 1000),
    _loop('flatten_dict', lambda: Serializer(list[_FlatDict]), [_flat_dict(i) for i in range(50)], 1000),
    _loop(
        'bytes',
        lambda: Serializer(list[bytes]),
        [bytes(range(i, i + 64)) for i in range(50)],
        1000,
        ops=('dict_load', 'dict_dump', *_MSGPACK_ONLY),
    ),
    _loop(
        'any',
        lambda: Serializer(dict[str, Any]),
        {
            f'key-{i}': [{'nums': [1.5, i, None], 'ok': i % 2 == 0}, f'text-{i}', i * 0.25, None][i % 4]
            for i in range(50)
        },
        1000,
    ),
    _loop(
        'checked_string',
        lambda: Serializer(list[Annotated[str, MinLength(1), MaxLength(64)]]),
        _STRINGS_50,
        1000,
    ),
    _loop(
        'checked_array',
        lambda: Serializer(list[Annotated[list[int], MinLength(1), MaxLength(10)]]),
        [list(range(i % 8 + 1)) for i in range(50)],
        1000,
    ),
    _loop(
        'checked_dict',
        lambda: Serializer(list[Annotated[dict[str, int], MinLength(1), MaxLength(100)]]),
        [{f'k{j}': j for j in range(i % 5 + 1)} for i in range(50)],
        1000,
    ),
    _loop(
        'bounded_int',
        lambda: Serializer(list[Annotated[int, Min(0), Max(10_000)]]),
        [i * 37 % 10_000 for i in range(50)],
        1000,
    ),
    _loop(
        'bounded_float',
        lambda: Serializer(list[Annotated[float, Min(0.0), Max(10_000.0)]]),
        [i * 37.25 % 10_000 for i in range(50)],
        1000,
    ),
    _loop('uuid', lambda: Serializer(list[uuid.UUID]), [uuid.UUID(int=i * 7919 + 1) for i in range(50)], 1000),
    _loop(
        'time',
        lambda: Serializer(list[time]),
        [time(i % 24, i % 60, (i * 7) % 60, i * 1000) for i in range(50)],
        1000,
    ),
    _loop(
        'custom_encoder',
        lambda: Serializer(list[Annotated[str, CustomEncoder[str, str](serialize=str.upper, deserialize=str.lower)]]),
        _STRINGS_50,
        1000,
    ),
    _loop(
        'never',
        lambda: Serializer(list[Never]),
        [0],
        10_000,
        ops=(*LOAD_OPS, 'dict_dump', 'json_dump', 'msgpack_dump'),
        items=1,
        expect_error=True,
    ),
]

_G_STRINGS = [f'string-number-{i}' for i in range(1000)]

# The guard benches' exact shapes and sizes (bench/test_encoders.py, test_codec_encoders.py, test_flatten.py).
FLOOR: list[CoverageLoop] = [
    _loop(
        'list_str_pattern',
        lambda: Serializer(list[Annotated[str, Pattern(r'^string-number-\d+$')]]),
        _G_STRINGS,
        50,
    ),
    _loop(
        'list_str_constrained',
        lambda: Serializer(
            Annotated[list[Annotated[str, MinLength(1), MaxLength(64)]], MinLength(1), MaxLength(10_000)]
        ),
        _G_STRINGS,
        50,
    ),
    _loop(
        'list_literal',
        lambda: Serializer(list[Literal['foo', 'bar', 1, 2, True]]),
        ['foo', 'bar', 1, 2, True] * 200,
        50,
    ),
    _loop(
        'dict_constrained',
        lambda: Serializer(Annotated[dict[str, int], MinLength(1), MaxLength(10_000)]),
        {str(i): i for i in range(1000)},
        50,
    ),
    _loop('tuple_simple_types', lambda: Serializer(tuple[int, str, bool]), (123, 'foo', True), 50_000, items=1),
    _loop(
        'flatten_struct',
        lambda: Serializer(_FlatStruct),
        _FlatStruct('John Doe', 30, _Address('123 Main St', 'New York', 'USA')),
        50_000,
        items=1,
    ),
    _loop(
        'flatten_dict',
        lambda: Serializer(_FlatDict),
        _FlatDict(
            'Jane Smith', 25, {'department': 'Engineering', 'level': 'Senior', 'projects': ['Project A', 'Project B']}
        ),
        50_000,
        items=1,
    ),
    _loop(
        'flatten_struct_typeddict',
        lambda: Serializer(_FlatStructTD),
        _FlatStructTD(
            name='John Doe', age=30, address=_AddressTD(street='123 Main St', city='New York', country='USA')
        ),
        50_000,
        items=1,
    ),
    _loop(
        'flatten_dict_typeddict',
        lambda: Serializer(_FlatDictTD),
        _FlatDictTD(
            name='Jane Smith',
            age=25,
            metadata={'department': 'Engineering', 'level': 'Senior', 'projects': ['Project A', 'Project B']},
        ),
        50_000,
        items=1,
    ),
]

_LOOP_PREFIXES = ('coverage:', 'floor:')


def _find_loop(scenario: str) -> CoverageLoop:
    prefix, name = scenario.split(':', 1)
    for c in COVERAGE if prefix == 'coverage' else FLOOR:
        if c.name == name:
            return c
    raise KeyError(scenario)


def _loop_payload(loop: CoverageLoop, ser: Serializer, op: str) -> Any:
    if loop.expect_error:
        if op.endswith('dump') or op == 'dict_load':
            return loop.value
        if op == 'json_load':
            return json.dumps(loop.value).encode()
        return _ANY.dump(loop.value, codec=MSGPACK)
    if op.endswith('dump'):
        return loop.value
    return ser.dump(loop.value, codec={'dict': None, 'json': JSON, 'msgpack': MSGPACK}[op.split('_', maxsplit=1)[0]])


def _run_loop(u: Unit) -> None:
    loop = _find_loop(u.scenario)
    ser = loop.serializer_factory()
    sc = Scenario(u.scenario, 'train', 'flat', loop.ops, ser, [], [], [])
    payload = _loop_payload(loop, ser, u.op)
    fn = bound_call(u.op, sc, payload)
    for _ in range(u.count):
        if not loop.expect_error:
            fn()
            continue
        try:
            fn()
        except ValidationError:
            continue
        raise AssertionError(f'{u.scenario}: {u.op} loaded successfully')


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


# --- calibration ---

TARGETS: dict[str, dict[str, float]] = {
    'path': {'dict': 0.40, 'json': 0.40, 'msgpack': 0.20},
    'direction': {'load': 0.50, 'dump': 0.50},
    'group': {'flat': 0.65, 'tagged': 0.30, 'query': 0.05},
}
MIXES: dict[str, dict[str, dict[str, float]]] = {
    'start': TARGETS,
    'dict_heavy': {**TARGETS, 'path': {'dict': 0.60, 'json': 0.30, 'msgpack': 0.10}},
    'codec_heavy': {**TARGETS, 'path': {'dict': 0.25, 'json': 0.50, 'msgpack': 0.25}},
}


# Within-group mass weights (default 1.0); the non-ASCII sources are raised to reach the text target.
SCENARIO_WEIGHTS: dict[str, float] = {'listing_search': 2.5, 'openalex_works': 1.5}


def _scenario_units() -> list[tuple[str, str]]:
    return [(n, op) for n in scenario_names('train') for op in _scenario(n).ops]


def solve_counts(
    costs: dict[tuple[str, str], float], targets: dict[str, dict[str, float]], budget: float
) -> dict[tuple[str, str], int]:
    """Repetitions per unit so that cost x count follows `targets`, `budget` being the total scenario mass."""
    names = scenario_names('train')
    per_group = {
        g: sum(SCENARIO_WEIGHTS.get(n, 1.0) for n in names if _scenario(n).group == g) for g in targets['group']
    }
    out = {}
    for name, op in _scenario_units():
        group = _scenario(name).group
        share = targets['group'][group] * SCENARIO_WEIGHTS.get(name, 1.0) / per_group[group]
        if op != 'query_params':
            path, direction = op.split('_')
            share *= targets['path'][path] * targets['direction'][direction]
        out[(name, op)] = max(1, round(share * budget / costs[(name, op)]))
    return out


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


@functools.cache
def _string_bytes(name: str, op: str) -> tuple[int, int]:
    """(non-ASCII, all) UTF-8 bytes of keys and values in one pass; every op of a scenario reads the same documents."""
    sc = _scenario(name)
    docs = [json.loads(d) for d in sc.docs] + [dict(q) for q in sc.queries]
    sizes = [len(s.encode()) for d in docs for s in _strings(d)]
    ascii_sizes = [len(s) for d in docs for s in _strings(d) if s.isascii()]
    return sum(sizes) - sum(ascii_sizes), sum(sizes)


def non_ascii_weighted(counts: dict[tuple[str, str], int]) -> float:
    non_ascii = total = 0
    for (name, op), count in counts.items():
        n, t = _string_bytes(name, op)
        non_ascii += n * count
        total += t * count
    return non_ascii / total if total else 0.0


def _loop_costs(costs: dict[tuple[str, str], float], tier: str) -> float:
    loops = COVERAGE if tier == 'coverage' else FLOOR
    return sum(costs.get((f'{tier}:{c.name}', op), 1.0) * c.count for c in loops for op in c.ops)


def mix_report(counts: dict[tuple[str, str], int], costs: dict[tuple[str, str], float]) -> dict[str, float]:
    """Realised shares by cost mass; path and direction exclude query, group excludes invalid and coverage."""
    mass = {k: costs[k] * c for k, c in counts.items()}
    path: dict[str, float] = dict.fromkeys(TARGETS['path'], 0.0)
    direction: dict[str, float] = dict.fromkeys(TARGETS['direction'], 0.0)
    group: dict[str, float] = dict.fromkeys(TARGETS['group'], 0.0)
    invalid_mass = invalid_calls_total = load_calls_total = 0.0
    for (name, op), m in mass.items():
        group[_scenario(name).group] += m
        if op != 'query_params':
            p, d = op.split('_')
            path[p] += m
            direction[d] += m
    for name in {n for n, _ in counts}:
        sc = _scenario(name)
        calls = invalid_calls(sc, counts)
        invalid_calls_total += calls
        load_calls_total += load_calls(sc, counts)
        invalid_mass += calls * costs.get((name, INVALID), 1.0)
    coverage_mass = _loop_costs(costs, 'coverage')
    scenario_mass = sum(mass.values())
    out: dict[str, float] = {}
    for dim, shares in (('path', path), ('direction', direction), ('group', group)):
        total = sum(shares.values())
        out.update({f'{dim}.{k}': v / total for k, v in shares.items()})
    out['coverage'] = coverage_mass / (scenario_mass + invalid_mass + coverage_mass)
    out['invalid_load_calls'] = invalid_calls_total / load_calls_total if load_calls_total else 0.0
    out['non_ascii_weighted'] = non_ascii_weighted(counts)
    return out


def _median_seconds(fn: Callable[[], Any], batch: float = 0.02, reps: int = 5) -> float:
    fn()
    t0 = _time.perf_counter()
    fn()
    k = max(1, math.ceil(batch / max(_time.perf_counter() - t0, 1e-9)))
    times = []
    for _ in range(reps):
        t0 = _time.perf_counter()
        for _ in range(k):
            fn()
        times.append((_time.perf_counter() - t0) / k)
    return statistics.median(times)


def _pass(fn: Callable[[Any], Any], inputs: list[Any]) -> None:
    for x in inputs:
        fn(x)


def measure_wall_costs() -> dict[tuple[str, str], float]:
    """Seconds per pass (per call for invalid_load, per loop call for coverage and floor loops)."""
    costs: dict[tuple[str, str], float] = {}
    for name in scenario_names('train'):
        sc = _scenario(name)
        for op in sc.ops:
            inputs, fn = OPS_IMPL[op](sc)
            costs[(name, op)] = _median_seconds(functools.partial(_pass, fn, inputs))
        if any(op in LOAD_OPS for op in sc.ops):
            n = len(mutations(sc))
            costs[(name, INVALID)] = _median_seconds(functools.partial(run_invalid, sc, n)) / n
    for prefix, loops in (('coverage', COVERAGE), ('floor', FLOOR)):
        for loop in loops:
            for op in loop.ops:
                u = Unit(f'{prefix}:{loop.name}', op, loop.count)
                costs[(u.scenario, op)] = (
                    _median_seconds(functools.partial(run_unit, u), batch=0.0, reps=3) / loop.count
                )
    return costs


def _literal(name: str, table: dict[tuple[str, str], Any], fmt: str) -> str:
    rows = ''.join(f'    {k!r}: {format(v, fmt)},\n' for k, v in sorted(table.items()))
    return f'{name} = {{\n{rows}}}'


def calibrate(mix: str, budget: float, costs: dict[tuple[str, str], float]) -> str:
    counts = solve_counts(costs, MIXES[mix], budget)
    report = mix_report(counts, costs)
    lines = '\n'.join(f'{k}: {v:.4f}' for k, v in report.items())
    return f'{_literal("COSTS", costs, ".3e")}\n\n{_literal("COUNTS", counts, "d")}\n\n{lines}'


def _load_costs(path: str) -> dict[tuple[str, str], float]:
    with open(path) as f:
        return {tuple(k.split(' ', 1)): float(v) for k, v in json.load(f).items()}  # type: ignore[misc]


# --- CLI ---


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m bench.pgo_workload')
    parser.add_argument('--shard', default='0/1', metavar='i/n')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--tier', choices=TIERS, help='default: $PGO_TIER, else coverage')
    parser.add_argument('--calibrate', action='store_true', help='print COSTS, COUNTS and the realised mix')
    parser.add_argument(
        '--costs-from', default='wall', metavar='wall|FILE', help='wall, or a JSON {"scenario op": cost}'
    )
    parser.add_argument('--budget', type=float, default=30.0, help='scenario mass in single-process cost units')
    parser.add_argument('--mix', choices=MIXES, default='start')
    args = parser.parse_args(argv)
    if args.calibrate:
        costs = measure_wall_costs() if args.costs_from == 'wall' else _load_costs(args.costs_from)
        print(calibrate(args.mix, args.budget, costs))  # noqa: T201
        return 0
    i, n = (int(x) for x in args.shard.split('/'))
    if not 0 <= i < n:
        parser.error('--shard must be i/n with 0 <= i < n')
    tier = args.tier or os.environ.get('PGO_TIER', 'coverage')
    if tier not in TIERS:
        parser.error(f'PGO_TIER must be one of {TIERS}')
    selected = shard(units(tier), COSTS, i, n)
    for u in selected:
        if args.list:
            print(f'{u.scenario} {u.op} count={u.count} cost={COSTS.get((u.scenario, u.op), 1.0) * u.count}')  # noqa: T201
        else:
            run_unit(u)
    return 0


if __name__ == '__main__':
    sys.exit(main())
