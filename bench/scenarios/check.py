import argparse
import hashlib
import json
import sys
from typing import Any

from serpyco_rs import JSON, MSGPACK

from . import SCENARIOS, Scenario, load_scenario, scenario_names


def _records(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        # Known wrappers: OpenAlex `results`, Stripe list `data`, Wikidata `entities` (keyed by id).
        for field in ('results', 'data'):
            if isinstance(value.get(field), list) and value[field]:
                return value[field]
        if isinstance(value.get('entities'), dict) and value['entities']:
            return list(value['entities'].values())
    return [value]


def record_keys(sc: Scenario) -> set[str]:
    """sha256 per record; lists and known wrappers (results, data, entities) are split into items."""
    keys = set()
    for doc in sc.docs:
        for record in _records(json.loads(doc)):
            keys.add(hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest())
    return keys


def run(name: str) -> str:
    sc = load_scenario(name)
    ser = sc.serializer
    for doc, mp_doc in zip(sc.docs, sc.msgpack_docs):
        expected = ser.load(json.loads(doc))
        assert ser.load(doc, codec=JSON) == expected, f'{name}: json load differs from dict load'
        assert ser.load(mp_doc, codec=MSGPACK) == expected, f'{name}: msgpack load differs from dict load'
        assert ser.load(ser.dump(expected, codec=JSON), codec=JSON) == expected, f'{name}: json roundtrip'
        assert ser.load(ser.dump(expected, codec=MSGPACK), codec=MSGPACK) == expected, f'{name}: msgpack roundtrip'
        assert ser.load(json.loads(json.dumps(ser.dump(expected)))) == expected, f'{name}: dict roundtrip'
    for query in sc.queries:
        ser.load_query_params(query)
    total = sum(map(len, sc.docs))
    non_ascii = sum(1 for d in sc.docs for b in d if b >= 0x80)
    share = non_ascii / total if total else 0.0
    return f'{name}: docs={len(sc.docs)} queries={len(sc.queries)} bytes={total} non_ascii={share:.1%}'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m bench.scenarios.check')
    parser.add_argument('--kind', choices=('train', 'dev', 'final'))
    parser.add_argument('names', nargs='*')
    args = parser.parse_args(argv)
    unknown = [n for n in args.names if n not in SCENARIOS]
    if unknown:
        parser.error(f'unknown scenarios: {", ".join(unknown)}')
    for name in args.names or scenario_names(args.kind):
        print(run(name))  # noqa: T201
    return 0


if __name__ == '__main__':
    sys.exit(main())
