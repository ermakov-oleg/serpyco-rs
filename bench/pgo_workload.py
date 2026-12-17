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
import random
import statistics
import sys
import time as _time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import time
from types import MappingProxyType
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
from .scenarios._data import read_jsonl


INVALID = 'invalid_load'
INVALID_SHARE = 0.02
LOAD_OPS = ('dict_load', 'json_load', 'msgpack_load')
TIERS = ('scenarios', 'coverage', 'floor')
DEFAULT_TIER = 'floor'
TEXT_SHARES = (10, 25, 40)
DEFAULT_TEXT_SHARE = 10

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


# Frozen by `python -m bench.pgo_workload --calibrate --costs-from <callgrind Ir JSON> --budget 7.317e11` (mix `start`).
# Repetitions of a full pass over a unit's inputs.
COUNTS: dict[tuple[str, str], int] = {
    ('adaptive_cards', 'dict_dump'): 2799,
    ('adaptive_cards', 'dict_load'): 2435,
    ('adaptive_cards', 'json_dump'): 2210,
    ('adaptive_cards', 'json_load'): 1809,
    ('adaptive_cards', 'msgpack_dump'): 1169,
    ('adaptive_cards', 'msgpack_load'): 1134,
    ('github_rest_issues', 'dict_dump'): 1608,
    ('github_rest_issues', 'dict_load'): 1988,
    ('github_rest_issues', 'json_dump'): 1764,
    ('github_rest_issues', 'json_load'): 842,
    ('github_rest_issues', 'msgpack_dump'): 1151,
    ('github_rest_issues', 'msgpack_load'): 620,
    ('github_rest_pulls', 'dict_dump'): 488,
    ('github_rest_pulls', 'dict_load'): 470,
    ('github_rest_pulls', 'json_dump'): 538,
    ('github_rest_pulls', 'json_load'): 239,
    ('github_rest_pulls', 'msgpack_dump'): 353,
    ('github_rest_pulls', 'msgpack_load'): 163,
    ('github_rest_repo', 'dict_dump'): 14943,
    ('github_rest_repo', 'dict_load'): 13617,
    ('github_rest_repo', 'json_dump'): 15073,
    ('github_rest_repo', 'json_load'): 7404,
    ('github_rest_repo', 'msgpack_dump'): 9525,
    ('github_rest_repo', 'msgpack_load'): 4993,
    ('github_webhooks_issues', 'dict_dump'): 2948,
    ('github_webhooks_issues', 'dict_load'): 3363,
    ('github_webhooks_issues', 'json_dump'): 1209,
    ('github_webhooks_issues', 'json_load'): 1007,
    ('github_webhooks_issues', 'msgpack_dump'): 756,
    ('github_webhooks_issues', 'msgpack_load'): 989,
    ('github_webhooks_pull_request', 'dict_dump'): 1631,
    ('github_webhooks_pull_request', 'dict_load'): 1904,
    ('github_webhooks_pull_request', 'json_dump'): 641,
    ('github_webhooks_pull_request', 'json_load'): 521,
    ('github_webhooks_pull_request', 'msgpack_dump'): 405,
    ('github_webhooks_pull_request', 'msgpack_load'): 537,
    ('github_webhooks_push', 'dict_dump'): 27186,
    ('github_webhooks_push', 'dict_load'): 31327,
    ('github_webhooks_push', 'json_dump'): 29140,
    ('github_webhooks_push', 'json_load'): 12782,
    ('github_webhooks_push', 'msgpack_dump'): 21301,
    ('github_webhooks_push', 'msgpack_load'): 9594,
    ('listing_search', 'dict_dump'): 2023,
    ('listing_search', 'dict_load'): 1495,
    ('listing_search', 'json_dump'): 1932,
    ('listing_search', 'json_load'): 668,
    ('listing_search', 'msgpack_dump'): 1141,
    ('listing_search', 'msgpack_load'): 444,
    ('openalex_works', 'dict_dump'): 3177,
    ('openalex_works', 'dict_load'): 2592,
    ('openalex_works', 'json_dump'): 4047,
    ('openalex_works', 'json_load'): 1447,
    ('openalex_works', 'msgpack_dump'): 2377,
    ('openalex_works', 'msgpack_load'): 878,
    ('search_query_params', 'query_params'): 37423,
    ('stripe', 'dict_dump'): 2376,
    ('stripe', 'dict_load'): 2657,
    ('stripe', 'json_dump'): 1499,
    ('stripe', 'json_load'): 1011,
    ('stripe', 'msgpack_dump'): 836,
    ('stripe', 'msgpack_load'): 877,
}

# Cost of ONE pass over a unit's inputs in callgrind Ir (invalid_load, coverage and floor loops: one call).
# The scalar floor and text rows are wall-derived estimates, not callgrind Ir; re-measure before re-freezing COUNTS.
# coverage:any_sequence / any_mapping / var_tuple copy coverage:bool / dict_bool / bool (same shapes)
# until calibrated on the perf host.
COSTS: dict[tuple[str, str], float] = {
    ('adaptive_cards', 'dict_dump'): 3.921e06,
    ('adaptive_cards', 'dict_load'): 4.508e06,
    ('adaptive_cards', 'invalid_load'): 9.778e05,
    ('adaptive_cards', 'json_dump'): 4.966e06,
    ('adaptive_cards', 'json_load'): 6.069e06,
    ('adaptive_cards', 'msgpack_dump'): 4.696e06,
    ('adaptive_cards', 'msgpack_load'): 4.839e06,
    ('coverage:any', 'dict_dump'): 2.136e04,
    ('coverage:any', 'dict_load'): 2.148e04,
    ('coverage:any', 'json_dump'): 6.663e04,
    ('coverage:any', 'json_load'): 1.139e05,
    ('coverage:any', 'msgpack_dump'): 3.763e04,
    ('coverage:any', 'msgpack_load'): 9.035e04,
    ('coverage:any_mapping', 'dict_dump'): 1.885e04,
    ('coverage:any_mapping', 'dict_load'): 2.024e04,
    ('coverage:any_mapping', 'json_dump'): 2.827e04,
    ('coverage:any_mapping', 'json_load'): 6.819e04,
    ('coverage:any_mapping', 'msgpack_dump'): 1.727e04,
    ('coverage:any_mapping', 'msgpack_load'): 4.622e04,
    ('coverage:any_sequence', 'dict_dump'): 3.918e03,
    ('coverage:any_sequence', 'dict_load'): 5.270e03,
    ('coverage:any_sequence', 'json_dump'): 6.586e03,
    ('coverage:any_sequence', 'json_load'): 1.136e04,
    ('coverage:any_sequence', 'msgpack_dump'): 5.326e03,
    ('coverage:any_sequence', 'msgpack_load'): 6.808e03,
    ('coverage:bool', 'dict_dump'): 3.918e03,
    ('coverage:bool', 'dict_load'): 5.270e03,
    ('coverage:bool', 'json_dump'): 6.586e03,
    ('coverage:bool', 'json_load'): 1.136e04,
    ('coverage:bool', 'msgpack_dump'): 5.326e03,
    ('coverage:bool', 'msgpack_load'): 6.808e03,
    ('coverage:bounded_float', 'dict_dump'): 5.224e03,
    ('coverage:bounded_float', 'dict_load'): 7.621e03,
    ('coverage:bounded_float', 'json_dump'): 4.296e04,
    ('coverage:bounded_float', 'json_load'): 3.632e04,
    ('coverage:bounded_float', 'msgpack_dump'): 7.906e03,
    ('coverage:bounded_float', 'msgpack_load'): 1.455e04,
    ('coverage:bounded_int', 'dict_dump'): 5.162e03,
    ('coverage:bounded_int', 'dict_load'): 8.565e03,
    ('coverage:bounded_int', 'json_dump'): 1.118e04,
    ('coverage:bounded_int', 'json_load'): 2.635e04,
    ('coverage:bounded_int', 'msgpack_dump'): 1.002e04,
    ('coverage:bounded_int', 'msgpack_load'): 1.864e04,
    ('coverage:bytes', 'dict_dump'): 5.221e03,
    ('coverage:bytes', 'dict_load'): 5.321e03,
    ('coverage:bytes', 'msgpack_dump'): 1.170e04,
    ('coverage:bytes', 'msgpack_load'): 1.915e04,
    ('coverage:checked_array', 'dict_dump'): 2.830e04,
    ('coverage:checked_array', 'dict_load'): 4.029e04,
    ('coverage:checked_array', 'json_dump'): 3.960e04,
    ('coverage:checked_array', 'json_load'): 1.035e05,
    ('coverage:checked_array', 'msgpack_dump'): 3.707e04,
    ('coverage:checked_array', 'msgpack_load'): 7.910e04,
    ('coverage:checked_dict', 'dict_dump'): 7.093e04,
    ('coverage:checked_dict', 'dict_load'): 8.004e04,
    ('coverage:checked_dict', 'json_dump'): 7.480e04,
    ('coverage:checked_dict', 'json_load'): 1.779e05,
    ('coverage:checked_dict', 'msgpack_dump'): 6.145e04,
    ('coverage:checked_dict', 'msgpack_load'): 1.523e05,
    ('coverage:checked_string', 'dict_dump'): 5.221e03,
    ('coverage:checked_string', 'dict_load'): 8.924e03,
    ('coverage:checked_string', 'json_dump'): 1.574e04,
    ('coverage:checked_string', 'json_load'): 3.362e04,
    ('coverage:checked_string', 'msgpack_dump'): 1.033e04,
    ('coverage:checked_string', 'msgpack_load'): 2.559e04,
    ('coverage:custom_encoder', 'dict_dump'): 2.336e04,
    ('coverage:custom_encoder', 'dict_load'): 2.326e04,
    ('coverage:custom_encoder', 'json_dump'): 4.078e04,
    ('coverage:custom_encoder', 'json_load'): 5.311e04,
    ('coverage:custom_encoder', 'msgpack_dump'): 3.552e04,
    ('coverage:custom_encoder', 'msgpack_load'): 4.363e04,
    ('coverage:dict_bool', 'dict_dump'): 1.885e04,
    ('coverage:dict_bool', 'dict_load'): 2.024e04,
    ('coverage:dict_bool', 'json_dump'): 2.827e04,
    ('coverage:dict_bool', 'json_load'): 6.819e04,
    ('coverage:dict_bool', 'msgpack_dump'): 1.727e04,
    ('coverage:dict_bool', 'msgpack_load'): 4.622e04,
    ('coverage:dict_float', 'dict_dump'): 1.857e04,
    ('coverage:dict_float', 'dict_load'): 2.193e04,
    ('coverage:dict_float', 'json_dump'): 6.856e04,
    ('coverage:dict_float', 'json_load'): 8.491e04,
    ('coverage:dict_float', 'msgpack_dump'): 2.179e04,
    ('coverage:dict_float', 'msgpack_load'): 5.544e04,
    ('coverage:flatten_dict', 'dict_dump'): 1.891e05,
    ('coverage:flatten_dict', 'dict_load'): 2.776e05,
    ('coverage:flatten_dict', 'json_dump'): 3.704e05,
    ('coverage:flatten_dict', 'json_load'): 6.231e05,
    ('coverage:flatten_dict', 'msgpack_dump'): 3.274e05,
    ('coverage:flatten_dict', 'msgpack_load'): 5.618e05,
    ('coverage:flatten_struct', 'dict_dump'): 2.013e05,
    ('coverage:flatten_struct', 'dict_load'): 2.419e05,
    ('coverage:flatten_struct', 'json_dump'): 3.572e05,
    ('coverage:flatten_struct', 'json_load'): 5.317e05,
    ('coverage:flatten_struct', 'msgpack_dump'): 3.155e05,
    ('coverage:flatten_struct', 'msgpack_load'): 4.811e05,
    ('coverage:literal', 'dict_dump'): 1.022e04,
    ('coverage:literal', 'dict_load'): 1.047e04,
    ('coverage:literal', 'json_dump'): 1.954e04,
    ('coverage:literal', 'json_load'): 2.116e04,
    ('coverage:literal', 'msgpack_dump'): 1.659e04,
    ('coverage:literal', 'msgpack_load'): 1.690e04,
    ('coverage:never', 'dict_dump'): 1.022e04,
    ('coverage:never', 'dict_load'): 1.147e04,
    ('coverage:never', 'json_dump'): 1.044e04,
    ('coverage:never', 'json_load'): 1.100e04,
    ('coverage:never', 'msgpack_dump'): 1.050e04,
    ('coverage:never', 'msgpack_load'): 1.154e04,
    ('coverage:none', 'dict_dump'): 4.821e03,
    ('coverage:none', 'dict_load'): 4.921e03,
    ('coverage:none', 'json_dump'): 6.247e03,
    ('coverage:none', 'json_load'): 1.168e04,
    ('coverage:none', 'msgpack_dump'): 6.073e03,
    ('coverage:none', 'msgpack_load'): 8.050e03,
    ('coverage:pattern', 'dict_dump'): 5.221e03,
    ('coverage:pattern', 'dict_load'): 5.963e04,
    ('coverage:pattern', 'json_dump'): 1.573e04,
    ('coverage:pattern', 'json_load'): 8.454e04,
    ('coverage:pattern', 'msgpack_dump'): 1.051e04,
    ('coverage:pattern', 'msgpack_load'): 7.625e04,
    ('coverage:post_load', 'dict_dump'): 5.471e03,
    ('coverage:post_load', 'dict_load'): 1.422e04,
    ('coverage:post_load', 'json_dump'): 1.609e04,
    ('coverage:post_load', 'json_load'): 4.072e04,
    ('coverage:post_load', 'msgpack_dump'): 1.068e04,
    ('coverage:post_load', 'msgpack_load'): 3.144e04,
    ('coverage:root_bool', 'dict_dump'): 2.409e03,
    ('coverage:root_bool', 'dict_load'): 2.421e03,
    ('coverage:root_bool', 'json_dump'): 3.178e03,
    ('coverage:root_bool', 'json_load'): 2.928e03,
    ('coverage:root_bool', 'msgpack_dump'): 3.000e03,
    ('coverage:root_bool', 'msgpack_load'): 2.872e03,
    ('coverage:root_float', 'dict_dump'): 2.421e03,
    ('coverage:root_float', 'dict_load'): 2.455e03,
    ('coverage:root_float', 'json_dump'): 3.992e03,
    ('coverage:root_float', 'json_load'): 3.295e03,
    ('coverage:root_float', 'msgpack_dump'): 3.177e03,
    ('coverage:root_float', 'msgpack_load'): 2.992e03,
    ('coverage:root_int', 'dict_dump'): 2.421e03,
    ('coverage:root_int', 'dict_load'): 2.442e03,
    ('coverage:root_int', 'json_dump'): 3.231e03,
    ('coverage:root_int', 'json_load'): 3.219e03,
    ('coverage:root_int', 'msgpack_dump'): 3.203e03,
    ('coverage:root_int', 'msgpack_load'): 3.100e03,
    ('coverage:root_none', 'dict_dump'): 2.409e03,
    ('coverage:root_none', 'dict_load'): 2.412e03,
    ('coverage:root_none', 'json_dump'): 3.142e03,
    ('coverage:root_none', 'json_load'): 2.908e03,
    ('coverage:root_none', 'msgpack_dump'): 2.984e03,
    ('coverage:root_none', 'msgpack_load'): 2.872e03,
    ('coverage:root_str', 'dict_dump'): 2.424e03,
    ('coverage:root_str', 'dict_load'): 2.430e03,
    ('coverage:root_str', 'json_dump'): 3.370e03,
    ('coverage:root_str', 'json_load'): 3.302e03,
    ('coverage:root_str', 'msgpack_dump'): 3.226e03,
    ('coverage:root_str', 'msgpack_load'): 3.190e03,
    ('coverage:time', 'dict_dump'): 4.945e04,
    ('coverage:time', 'dict_load'): 3.220e04,
    ('coverage:time', 'json_dump'): 4.623e04,
    ('coverage:time', 'json_load'): 4.347e04,
    ('coverage:time', 'msgpack_dump'): 3.908e04,
    ('coverage:time', 'msgpack_load'): 3.786e04,
    ('coverage:tuple', 'dict_dump'): 7.483e04,
    ('coverage:tuple', 'dict_load'): 1.108e05,
    ('coverage:tuple', 'json_dump'): 1.018e05,
    ('coverage:tuple', 'json_load'): 1.912e05,
    ('coverage:tuple', 'msgpack_dump'): 6.171e04,
    ('coverage:tuple', 'msgpack_load'): 1.544e05,
    ('coverage:typed_dict', 'dict_dump'): 5.302e04,
    ('coverage:typed_dict', 'dict_load'): 5.444e04,
    ('coverage:typed_dict', 'json_dump'): 4.511e04,
    ('coverage:typed_dict', 'json_load'): 1.081e05,
    ('coverage:typed_dict', 'msgpack_dump'): 4.081e04,
    ('coverage:typed_dict', 'msgpack_load'): 8.950e04,
    ('coverage:uuid', 'dict_dump'): 3.868e05,
    ('coverage:uuid', 'dict_load'): 5.570e05,
    ('coverage:uuid', 'json_dump'): 4.019e05,
    ('coverage:uuid', 'json_load'): 5.908e05,
    ('coverage:uuid', 'msgpack_dump'): 3.941e05,
    ('coverage:uuid', 'msgpack_load'): 5.798e05,
    ('coverage:var_tuple', 'dict_dump'): 3.918e03,
    ('coverage:var_tuple', 'dict_load'): 5.270e03,
    ('coverage:var_tuple', 'json_dump'): 6.586e03,
    ('coverage:var_tuple', 'json_load'): 1.136e04,
    ('coverage:var_tuple', 'msgpack_dump'): 5.326e03,
    ('coverage:var_tuple', 'msgpack_load'): 6.808e03,
    ('floor:dict_constrained', 'dict_dump'): 4.069e05,
    ('floor:dict_constrained', 'dict_load'): 4.454e05,
    ('floor:dict_constrained', 'json_dump'): 4.513e05,
    ('floor:dict_constrained', 'json_load'): 1.296e06,
    ('floor:dict_constrained', 'msgpack_dump'): 3.270e05,
    ('floor:dict_constrained', 'msgpack_load'): 1.035e06,
    ('floor:flatten_dict', 'dict_dump'): 6.101e03,
    ('floor:flatten_dict', 'dict_load'): 7.805e03,
    ('floor:flatten_dict', 'json_dump'): 1.091e04,
    ('floor:flatten_dict', 'json_load'): 1.512e04,
    ('floor:flatten_dict', 'msgpack_dump'): 9.998e03,
    ('floor:flatten_dict', 'msgpack_load'): 1.392e04,
    ('floor:flatten_dict_typeddict', 'dict_dump'): 5.850e03,
    ('floor:flatten_dict_typeddict', 'dict_load'): 6.851e03,
    ('floor:flatten_dict_typeddict', 'json_dump'): 1.064e04,
    ('floor:flatten_dict_typeddict', 'json_load'): 1.415e04,
    ('floor:flatten_dict_typeddict', 'msgpack_dump'): 9.830e03,
    ('floor:flatten_dict_typeddict', 'msgpack_load'): 1.296e04,
    ('floor:flatten_struct', 'dict_dump'): 6.344e03,
    ('floor:flatten_struct', 'dict_load'): 7.132e03,
    ('floor:flatten_struct', 'json_dump'): 1.074e04,
    ('floor:flatten_struct', 'json_load'): 1.325e04,
    ('floor:flatten_struct', 'msgpack_dump'): 9.294e03,
    ('floor:flatten_struct', 'msgpack_load'): 1.226e04,
    ('floor:flatten_struct_typeddict', 'dict_dump'): 5.808e03,
    ('floor:flatten_struct_typeddict', 'dict_load'): 5.194e03,
    ('floor:flatten_struct_typeddict', 'json_dump'): 1.014e04,
    ('floor:flatten_struct_typeddict', 'json_load'): 1.129e04,
    ('floor:flatten_struct_typeddict', 'msgpack_dump'): 8.758e03,
    ('floor:flatten_struct_typeddict', 'msgpack_load'): 1.030e04,
    ('floor:list_bool', 'dict_dump'): 2.838e04,
    ('floor:list_bool', 'dict_load'): 6.714e04,
    ('floor:list_bool', 'json_dump'): 1.012e05,
    ('floor:list_bool', 'json_load'): 1.702e05,
    ('floor:list_bool', 'msgpack_dump'): 3.282e04,
    ('floor:list_bool', 'msgpack_load'): 6.532e04,
    ('floor:list_float', 'dict_dump'): 3.402e04,
    ('floor:list_float', 'dict_load'): 7.998e04,
    ('floor:list_float', 'json_dump'): 8.089e05,
    ('floor:list_float', 'json_load'): 6.621e05,
    ('floor:list_float', 'msgpack_dump'): 9.090e04,
    ('floor:list_float', 'msgpack_load'): 2.924e05,
    ('floor:list_literal', 'dict_dump'): 2.086e05,
    ('floor:list_literal', 'dict_load'): 2.068e05,
    ('floor:list_literal', 'json_dump'): 3.359e05,
    ('floor:list_literal', 'json_load'): 4.020e05,
    ('floor:list_literal', 'msgpack_dump'): 2.911e05,
    ('floor:list_literal', 'msgpack_load'): 3.120e05,
    ('floor:list_str_constrained', 'dict_dump'): 5.938e04,
    ('floor:list_str_constrained', 'dict_load'): 1.334e05,
    ('floor:list_str_constrained', 'json_dump'): 2.621e05,
    ('floor:list_str_constrained', 'json_load'): 5.917e05,
    ('floor:list_str_constrained', 'msgpack_dump'): 1.509e05,
    ('floor:list_str_constrained', 'msgpack_load'): 4.509e05,
    ('floor:list_str_pattern', 'dict_dump'): 5.938e04,
    ('floor:list_str_pattern', 'dict_load'): 1.265e06,
    ('floor:list_str_pattern', 'json_dump'): 2.622e05,
    ('floor:list_str_pattern', 'json_load'): 1.724e06,
    ('floor:list_str_pattern', 'msgpack_dump'): 1.509e05,
    ('floor:list_str_pattern', 'msgpack_load'): 1.582e06,
    ('floor:tuple_simple_types', 'dict_dump'): 3.000e03,
    ('floor:tuple_simple_types', 'dict_load'): 3.030e03,
    ('floor:tuple_simple_types', 'json_dump'): 3.767e03,
    ('floor:tuple_simple_types', 'json_load'): 4.300e03,
    ('floor:tuple_simple_types', 'msgpack_dump'): 3.680e03,
    ('floor:tuple_simple_types', 'msgpack_load'): 4.016e03,
    ('github_rest_issues', 'dict_dump'): 7.396e06,
    ('github_rest_issues', 'dict_load'): 5.981e06,
    ('github_rest_issues', 'invalid_load'): -6.800e05,
    ('github_rest_issues', 'json_dump'): 6.741e06,
    ('github_rest_issues', 'json_load'): 1.412e07,
    ('github_rest_issues', 'msgpack_dump'): 5.164e06,
    ('github_rest_issues', 'msgpack_load'): 9.586e06,
    ('github_rest_pulls', 'dict_dump'): 2.438e07,
    ('github_rest_pulls', 'dict_load'): 2.530e07,
    ('github_rest_pulls', 'invalid_load'): 2.014e06,
    ('github_rest_pulls', 'json_dump'): 2.210e07,
    ('github_rest_pulls', 'json_load'): 4.976e07,
    ('github_rest_pulls', 'msgpack_dump'): 1.685e07,
    ('github_rest_pulls', 'msgpack_load'): 3.640e07,
    ('github_rest_repo', 'dict_dump'): 7.957e05,
    ('github_rest_repo', 'dict_load'): 8.732e05,
    ('github_rest_repo', 'invalid_load'): 8.091e05,
    ('github_rest_repo', 'json_dump'): 7.888e05,
    ('github_rest_repo', 'json_load'): 1.606e06,
    ('github_rest_repo', 'msgpack_dump'): 6.241e05,
    ('github_rest_repo', 'msgpack_load'): 1.191e06,
    ('github_webhooks_issues', 'dict_dump'): 3.724e06,
    ('github_webhooks_issues', 'dict_load'): 3.264e06,
    ('github_webhooks_issues', 'invalid_load'): 1.969e06,
    ('github_webhooks_issues', 'json_dump'): 9.081e06,
    ('github_webhooks_issues', 'json_load'): 1.090e07,
    ('github_webhooks_issues', 'msgpack_dump'): 7.260e06,
    ('github_webhooks_issues', 'msgpack_load'): 5.549e06,
    ('github_webhooks_pull_request', 'dict_dump'): 6.730e06,
    ('github_webhooks_pull_request', 'dict_load'): 5.765e06,
    ('github_webhooks_pull_request', 'invalid_load'): 3.217e06,
    ('github_webhooks_pull_request', 'json_dump'): 1.712e07,
    ('github_webhooks_pull_request', 'json_load'): 2.107e07,
    ('github_webhooks_pull_request', 'msgpack_dump'): 1.353e07,
    ('github_webhooks_pull_request', 'msgpack_load'): 1.022e07,
    ('github_webhooks_push', 'dict_dump'): 4.374e05,
    ('github_webhooks_push', 'dict_load'): 3.795e05,
    ('github_webhooks_push', 'invalid_load'): 5.270e05,
    ('github_webhooks_push', 'json_dump'): 4.080e05,
    ('github_webhooks_push', 'json_load'): 9.302e05,
    ('github_webhooks_push', 'msgpack_dump'): 2.791e05,
    ('github_webhooks_push', 'msgpack_load'): 6.196e05,
    ('listing_search', 'dict_dump'): 1.470e07,
    ('listing_search', 'dict_load'): 1.988e07,
    ('listing_search', 'invalid_load'): 7.243e05,
    ('listing_search', 'json_dump'): 1.539e07,
    ('listing_search', 'json_load'): 4.450e07,
    ('listing_search', 'msgpack_dump'): 1.303e07,
    ('listing_search', 'msgpack_load'): 3.349e07,
    ('openalex_works', 'dict_dump'): 5.613e06,
    ('openalex_works', 'dict_load'): 6.880e06,
    ('openalex_works', 'invalid_load'): 6.053e06,
    ('openalex_works', 'json_dump'): 4.407e06,
    ('openalex_works', 'json_load'): 1.233e07,
    ('openalex_works', 'msgpack_dump'): 3.751e06,
    ('openalex_works', 'msgpack_load'): 1.016e07,
    ('search_query_params', 'query_params'): 9.776e05,
    ('stripe', 'dict_dump'): 4.620e06,
    ('stripe', 'dict_load'): 4.131e06,
    ('stripe', 'invalid_load'): 2.504e06,
    ('stripe', 'json_dump'): 7.323e06,
    ('stripe', 'json_load'): 1.086e07,
    ('stripe', 'msgpack_dump'): 6.568e06,
    ('stripe', 'msgpack_load'): 6.256e06,
    ('text:sentences', 'json_dump'): 8.742e05,
    ('text:sentences', 'json_load'): 1.246e07,
    ('text:sentences', 'msgpack_dump'): 3.539e05,
    ('text:sentences', 'msgpack_load'): 3.952e06,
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


def units(tier: str = DEFAULT_TIER, text_share: int = DEFAULT_TEXT_SHARE) -> list[Unit]:
    if tier not in TIERS:
        raise ValueError(f'unknown tier {tier!r}')
    if text_share not in TEXT_COUNTS:
        raise ValueError(f'unknown text share {text_share!r}')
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
    out.extend(Unit(f'text:{c.name}', op, TEXT_COUNTS[text_share]) for c in TEXT for op in c.ops)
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
    # Small counts: only the wrappers need profile records; a heavier int-array loop shifts
    # indirect-call promotion in ArrayEncoder and regressed unrelated list benches.
    _loop('any_sequence', lambda: Serializer(Sequence[int]), tuple(range(50)), 20),
    _loop('any_mapping', lambda: Serializer(Mapping[str, int]), MappingProxyType({f'k{i}': i for i in range(50)}), 20),
    _loop('var_tuple', lambda: Serializer(tuple[int, ...]), tuple(range(50)), 20),
    _loop('bool', lambda: Serializer(list[bool]), [i % 3 == 0 for i in range(50)], 1000),
    _loop('none', lambda: Serializer(list[type(None)]), [None] * 50, 1000),
    _loop('dict_float', lambda: Serializer(dict[str, float]), {f'key-{i}': i * 1.5 for i in range(50)}, 1000),
    _loop('dict_bool', lambda: Serializer(dict[str, bool]), {f'key-{i}': i % 3 == 0 for i in range(50)}, 1000),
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
# The big list/dict loops carry FLOOR_COUNT (the old per-shape weight): at 50 the guard benches regressed +12..27% Ir.
FLOOR_COUNT = 10_000
# list[float] / list[bool] at FLOOR_COUNT would push the floor tier past its mass bound.
SCALAR_FLOOR_COUNT = 3_000
FLOOR: list[CoverageLoop] = [
    _loop(
        'list_str_pattern',
        lambda: Serializer(list[Annotated[str, Pattern(r'^string-number-\d+$')]]),
        _G_STRINGS,
        FLOOR_COUNT,
    ),
    _loop(
        'list_str_constrained',
        lambda: Serializer(
            Annotated[list[Annotated[str, MinLength(1), MaxLength(64)]], MinLength(1), MaxLength(10_000)]
        ),
        _G_STRINGS,
        FLOOR_COUNT,
    ),
    _loop(
        'list_literal',
        lambda: Serializer(list[Literal['foo', 'bar', 1, 2, True]]),
        ['foo', 'bar', 1, 2, True] * 200,
        FLOOR_COUNT,
    ),
    _loop('list_float', lambda: Serializer(list[float]), [i * 1.5 for i in range(1000)], SCALAR_FLOOR_COUNT),
    _loop('list_bool', lambda: Serializer(list[bool]), [True, False] * 500, SCALAR_FLOOR_COUNT),
    _loop(
        'dict_constrained',
        lambda: Serializer(Annotated[dict[str, int], MinLength(1), MaxLength(10_000)]),
        {str(i): i for i in range(1000)},
        FLOOR_COUNT,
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


def _text_items() -> list[str]:
    """1000 free-text strings (titles and descriptions, 70-437 bytes) from the training vocabulary."""
    vocab = {}
    for line in read_jsonl('listing_words.jsonl.gz'):
        doc = json.loads(line)
        vocab[doc['category']] = doc['items']
    frag = vocab['fragments']
    rng = random.Random(31_913)
    latin = ['WiFi', 'Smart TV', 'LED', 'ID', 'SPA', 'NEW']
    out = []
    for _ in range(1000):
        if rng.random() < 0.3:
            text = (
                f'{rng.choice(vocab["title_adjectives"])} {rng.choice(vocab["property_nouns"])}, '
                f'{rng.randint(1, 4)} {frag["rooms_word"]}, {rng.randint(18, 140)} {frag["area_unit"]}, '
                f'{frag["street_prefix"]} {rng.choice(vocab["streets"])}, {frag["house_prefix"]} {rng.randint(1, 120)}'
            )
        else:
            target = rng.randint(120, 400)
            parts: list[str] = []
            size = 0
            while True:
                sentence = rng.choice(vocab['sentences'])
                if size + len(sentence.encode()) > target and parts:
                    break
                parts.append(sentence)
                size += len(sentence.encode()) + 1
            text = ' '.join(parts)
            if rng.random() < 0.3:
                name = rng.choice(vocab['agency_words'])
                text += (
                    f' {frag["complex_prefix"]} \u00ab{name}\u00bb \u2014 {rng.randint(2, 40)} {frag["floor_word"]}.'
                )
        if rng.random() < 0.35:
            text += f' {rng.choice(latin)} {rng.randint(1, 9999)}'
        out.append(text)
    return out


# Frozen by `text_count_for`: the smallest count that lifts `non_ascii_bytes` to that percent, all else unchanged.
TEXT_COUNTS: dict[int, int] = {10: 474, 25: 4920, 40: 12197}
TEXT: list[CoverageLoop] = [
    _loop(
        'sentences',
        lambda: Serializer(list[str]),
        _text_items(),
        TEXT_COUNTS[DEFAULT_TEXT_SHARE],
        ops=('json_load', 'msgpack_load', 'json_dump', 'msgpack_dump'),
    )
]

_LOOP_PREFIXES = ('coverage:', 'floor:', 'text:')


def _find_loop(scenario: str) -> CoverageLoop:
    prefix, name = scenario.split(':', 1)
    for c in {'coverage': COVERAGE, 'floor': FLOOR, 'text': TEXT}[prefix]:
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


def _high_bit_bytes(strings: Iterator[str]) -> tuple[int, int]:
    """(bytes >= 0x80, all bytes) of the UTF-8 encoding: jiter's x86 string decode branches per byte."""
    encoded = [s.encode() for s in strings]
    return sum(sum(b >= 0x80 for b in e) for e in encoded), sum(len(e) for e in encoded)


@functools.cache
def _doc_string_bytes(name: str) -> tuple[int, int]:
    """(high-bit, all) UTF-8 string bytes of one pass over a scenario's JSON documents."""
    return _high_bit_bytes(s for d in _scenario(name).docs for s in _strings(json.loads(d)))


@functools.cache
def _loop_string_bytes(scenario: str) -> tuple[int, int]:
    """(high-bit, all) UTF-8 string bytes of one `json_load` payload of a coverage, floor or text loop."""
    loop = _find_loop(scenario)
    payload = _loop_payload(loop, loop.serializer_factory(), 'json_load')
    return _high_bit_bytes(_strings(json.loads(payload)))


def _non_ascii_totals(counts: dict[tuple[str, str], int], tier: str, text_share: int) -> tuple[int, int, int, int]:
    """(non-ASCII, all) string bytes of the valid JSON loads, without and with the text loop."""
    non_ascii = total = text_non_ascii = text_total = 0
    for (name, op), count in counts.items():
        if op == 'json_load':
            n, t = _doc_string_bytes(name)
            non_ascii += n * count
            total += t * count
    for u in units(tier, text_share):
        loop = _find_loop(u.scenario) if u.scenario.startswith(_LOOP_PREFIXES) else None
        if loop is not None and u.op == 'json_load' and not loop.expect_error:
            n, t = _loop_string_bytes(u.scenario)
            if u.scenario.startswith('text:'):
                text_non_ascii += n * u.count
                text_total += t * u.count
            else:
                non_ascii += n * u.count
                total += t * u.count
    return non_ascii, total, text_non_ascii, text_total


def non_ascii_bytes(
    counts: dict[tuple[str, str], int], tier: str = DEFAULT_TIER, text_share: int = DEFAULT_TEXT_SHARE
) -> float:
    """High-bit (>= 0x80) share of the string bytes the valid JSON-load calls parse, weighted by repetitions."""
    n, t, tn, tt = _non_ascii_totals(counts, tier, text_share)
    return (n + tn) / (t + tt) if t + tt else 0.0


def text_count_for(percent: int, counts: dict[tuple[str, str], int] = COUNTS, tier: str = DEFAULT_TIER) -> int:
    """Smallest text-loop count that brings `non_ascii_bytes` to `percent` (integer byte arithmetic, no timing)."""
    n, t, _, _ = _non_ascii_totals(counts, tier, DEFAULT_TEXT_SHARE)
    text_n, text_t = _loop_string_bytes('text:sentences')
    # (n + k * text_n) * 100 >= percent * (t + k * text_t), solved for k
    need = percent * t - 100 * n
    gain = 100 * text_n - percent * text_t
    if gain <= 0:
        raise ValueError(f'text loop cannot reach {percent}%')
    return max(1, -(-need // gain))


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
    out['non_ascii_bytes'] = non_ascii_bytes(counts)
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
    for prefix, loops in (('coverage', COVERAGE), ('floor', FLOOR), ('text', TEXT)):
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
    parser.add_argument('--tier', choices=TIERS, help=f'default: $PGO_TIER, else {DEFAULT_TIER}')
    parser.add_argument(
        '--text-share', type=int, choices=TEXT_SHARES, help=f'default: $PGO_TEXT_SHARE, else {DEFAULT_TEXT_SHARE}'
    )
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
    tier = args.tier or os.environ.get('PGO_TIER', DEFAULT_TIER)
    if tier not in TIERS:
        parser.error(f'PGO_TIER must be one of {TIERS}')
    text_share = args.text_share or int(os.environ.get('PGO_TEXT_SHARE') or DEFAULT_TEXT_SHARE)
    if text_share not in TEXT_SHARES:
        parser.error(f'PGO_TEXT_SHARE must be one of {TEXT_SHARES}')
    selected = shard(units(tier, text_share), COSTS, i, n)
    for u in selected:
        if args.list:
            print(f'{u.scenario} {u.op} count={u.count} cost={COSTS.get((u.scenario, u.op), 1.0) * u.count}')  # noqa: T201
        else:
            run_unit(u)
    return 0


if __name__ == '__main__':
    sys.exit(main())
