"""serpyco-rs against other libraries on API responses; every library gets the same document.

Kept out of CodSpeed: `bench/test_scenarios.py` tracks serpyco-rs itself on the scenario documents.
"""

import functools
import json
from pathlib import Path

import ormsgpack
import pytest

from ..scenarios import github_rest_pulls, load_scenario, openalex_works
from ..test_scenarios import _capped_doc
from . import github_issue
from .contenders import DICT, JSON_BYTES, MSGPACK_BYTES


MODELS = {
    'github pull': (github_rest_pulls.ROOT, 'github_rest_pulls'),
    'openalex works': (openalex_works.ROOT, 'openalex_works'),
    'github issue': (github_issue.Issue, None),
}
UNSUPPORTED = {
    ('github issue', 'msgspec_dataclass'),  # no aliases on a dataclass, and '+1' is no field name
    ('openalex works', 'serpyco'),  # no `datetime.date` without a custom encoder
}

CASES = [
    pytest.param(model, lib, suffix, make, id=f'{model}-{lib}{suffix}'.replace(' ', '_'))
    for suffix, contenders in (('', DICT), (' bytes', JSON_BYTES | MSGPACK_BYTES))
    for model in MODELS
    for lib, make in contenders.items()
    if (model, lib) not in UNSUPPORTED
]


@functools.cache
def _document(model: str) -> bytes:
    scenario = MODELS[model][1]
    if scenario is None:
        return (Path(__file__).parent / 'github_issue/data.json').read_bytes()
    return _capped_doc(load_scenario(scenario).docs)


def _setup(bench, op, model, lib, suffix, make):
    load, dump = make(MODELS[model][0])
    data = _document(model)
    if not suffix:
        data = json.loads(data)
    elif lib in MSGPACK_BYTES:
        data = ormsgpack.packb(json.loads(data))
    obj = load(data)
    dump(obj)  # warmup

    bench.group = f'{op} {model}' + (f' {"to" if op == "dump" else "from"} bytes' if suffix else '')
    bench.extra_info['lib'] = lib
    bench.extra_info['correct'] = load(dump(obj)) == obj
    # The others keep object caches that shift sys.gettotalrefcount even on a steady-state call.
    if lib not in ('serpyco_rs', 'serpyco_rs_codec', 'serpyco_rs_codec_msgpack'):
        bench.skip_refcount = True
    return load, dump, data, obj


@pytest.mark.parametrize(('model', 'lib', 'suffix', 'make'), CASES)
def test_dump(bench_or_check_refcount, model, lib, suffix, make):
    _, dump, _, obj = _setup(bench_or_check_refcount, 'dump', model, lib, suffix, make)
    bench_or_check_refcount(dump, obj)


@pytest.mark.parametrize(('model', 'lib', 'suffix', 'make'), CASES)
def test_load(bench_or_check_refcount, model, lib, suffix, make):
    load, _, data, _ = _setup(bench_or_check_refcount, 'load', model, lib, suffix, make)
    bench_or_check_refcount(load, data)
