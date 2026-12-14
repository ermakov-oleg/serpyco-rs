import dataclasses
import gzip
import hashlib
import importlib
import json

import pytest
from bench.scenarios import SCENARIOS, QueryDict, Scenario, _data, load_scenario, scenario_names
from bench.scenarios.check import record_keys, run


def _write_gz(path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, 'wb') as f:
        f.write(raw)


def _write_manifest(root, rel: str, raw: bytes) -> None:
    entry = {'source': 's', 'upstream_ref': 'r', 'licence': 'MIT', 'sha256': hashlib.sha256(raw).hexdigest()}
    (root / 'MANIFEST.json').write_text(json.dumps({rel: entry}))


def test_query_dict_getall():
    q = QueryDict({'labels': ['a', 'b'], 'state': ['open']})
    assert q.getall('labels') == ['a', 'b']
    assert q['state'] == 'open'
    assert q['labels'] == 'b'


def test_missing_training_data_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    with pytest.raises(FileNotFoundError, match=r'nope\.jsonl\.gz'):
        _data.read_jsonl('nope.jsonl.gz')


def test_manifest_hash_mismatch_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    _write_gz(tmp_path / 'x.jsonl.gz', b'{"a": 1}\n')
    manifest = {'x.jsonl.gz': {'source': 's', 'upstream_ref': 'r', 'licence': 'MIT', 'sha256': '0' * 64}}
    (tmp_path / 'MANIFEST.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='sha256'):
        _data.read_jsonl('x.jsonl.gz')


def test_manifest_hash_match_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    raw = b'{"a": 1}\n{"a": 2}\n'
    _write_gz(tmp_path / 'x.jsonl.gz', raw)
    manifest = {'x.jsonl.gz': {'sha256': hashlib.sha256(raw).hexdigest()}}
    (tmp_path / 'MANIFEST.json').write_text(json.dumps(manifest))
    assert _data.read_jsonl('x.jsonl.gz') == [b'{"a": 1}', b'{"a": 2}']


def test_missing_manifest_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    _write_gz(tmp_path / 'x.jsonl.gz', b'{"a": 1}\n')
    with pytest.raises(FileNotFoundError, match=r'MANIFEST\.json'):
        _data.read_jsonl('x.jsonl.gz')


def test_unlisted_file_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    _write_gz(tmp_path / 'x.jsonl.gz', b'{"a": 1}\n')
    (tmp_path / 'MANIFEST.json').write_text('{}')
    with pytest.raises(ValueError, match=r'x\.jsonl\.gz.*not listed'):
        _data.read_jsonl('x.jsonl.gz')


def test_empty_file_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    _write_gz(tmp_path / 'x.jsonl.gz', b'\n')
    _write_manifest(tmp_path, 'x.jsonl.gz', b'\n')
    with pytest.raises(ValueError, match='no documents'):
        _data.read_jsonl('x.jsonl.gz')


def test_reads_raw_utf8_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(_data, 'DATA_DIR', tmp_path)
    line = json.dumps({'t': '\u043f\u0440\u0438\u0432\u0435\u0442'}, ensure_ascii=False).encode()
    _write_gz(tmp_path / 'x.jsonl.gz', line + b'\n')
    _write_manifest(tmp_path, 'x.jsonl.gz', line + b'\n')
    assert _data.read_jsonl('x.jsonl.gz') == [line]


@pytest.mark.parametrize('name', scenario_names())
def test_scenario_check(name):
    run(name)


def test_holdout_records_disjoint():
    train = {d for n in scenario_names('train') for d in record_keys(load_scenario(n))}
    held = {d for k in ('dev', 'final') for n in scenario_names(k) for d in record_keys(load_scenario(n))}
    assert not train & held


@pytest.mark.parametrize(('attr', 'value'), [('KIND', 'bogus'), ('GROUP', 'github_rest')])
def test_invalid_kind_or_group_raises(attr, value, monkeypatch):
    module = importlib.import_module('bench.scenarios.github_rest_issues')
    monkeypatch.setattr(module, attr, value)
    with pytest.raises(ValueError, match='github_rest_issues'):
        load_scenario('github_rest_issues')


def test_kind_disagreeing_with_registry_raises(monkeypatch):
    monkeypatch.setitem(SCENARIOS, 'github_rest_issues', 'dev')
    with pytest.raises(ValueError, match=r'github_rest_issues.*registry'):
        load_scenario('github_rest_issues')


def _with_docs(*docs) -> Scenario:
    sc = load_scenario('github_rest_issues')
    return dataclasses.replace(sc, docs=[json.dumps(d).encode() for d in docs])


@pytest.mark.parametrize(
    ('wrap', 'doc_wrap'),
    [
        ('results', lambda items: {'meta': {'page': 1}, 'results': items}),
        ('data', lambda items: {'object': 'list', 'data': items, 'has_more': False}),
        ('entities', lambda items: {'entities': {f'Q{i}': e for i, e in enumerate(items)}}),
    ],
)
def test_record_keys_split_known_wrappers(wrap, doc_wrap):
    shared = {'id': 'shared', 'n': 1}
    train = _with_docs(doc_wrap([shared, {'id': 'a'}]))
    held = _with_docs(doc_wrap([{'id': 'b'}, shared]), [shared])
    assert record_keys(train) & record_keys(held) == record_keys(_with_docs(shared))


def test_record_keys_unwrapped_dict_is_one_record():
    assert len(record_keys(_with_docs({'id': 1, 'x': [1, 2]}))) == 1


def test_scenario_data_budget():
    total = sum(p.stat().st_size for p in _data.DATA_DIR.rglob('*.jsonl.gz'))
    assert total <= 2 * 1024 * 1024


def test_training_has_non_ascii_bytes():
    for n in ('listing_search', 'openalex_works'):
        docs = load_scenario(n).docs
        assert sum(sum(b > 127 for b in d) for d in docs) > 0.02 * sum(len(d) for d in docs)


def _record_ids(name: str) -> set[str]:
    ids: set[str] = set()
    for doc in load_scenario(name).docs:
        value = json.loads(doc)
        if not isinstance(value, dict):
            continue
        ids.update(w['id'] for w in value.get('results') or [] if isinstance(w, dict) and 'id' in w)
        if isinstance(value.get('entities'), dict):
            ids.update(value['entities'])
    return ids


def test_record_ids_unique_across_scenarios():
    seen: dict[str, str] = {}
    for name in scenario_names():
        for record_id in _record_ids(name):
            assert record_id not in seen, f'{record_id} is in both {seen[record_id]} and {name}'
            seen[record_id] = name


def test_final_set_is_second_held_out_set():
    assert scenario_names('final') == ['openalex_ru_v2', 'wikidata_v2', 'wikidata_lexemes_ru', 'cyrillic_strings_v2']
    for name in ('openalex_ru', 'wikidata_entities', 'query_holdout', 'cyrillic_strings'):
        assert SCENARIOS[name] == 'dev'


def test_lexemes_are_russian_with_forms_and_senses():
    lexemes = [e for d in load_scenario('wikidata_lexemes_ru').docs for e in json.loads(d)['entities'].values()]
    assert len(lexemes) >= 30
    assert {e['language'] for e in lexemes} == {'Q7737'}
    assert all(e['id'].startswith('L') and e['forms'] and e['senses'] for e in lexemes)
    assert max(len(d) for d in load_scenario('wikidata_lexemes_ru').docs) <= 20 * 1024


def test_cyrillic_strings_v2_come_from_openalex_ru_v2():
    works = [w for d in load_scenario('openalex_ru_v2').docs for w in json.loads(d)['results']]
    titles = {w['title'] for w in works}
    strings = [s for d in load_scenario('cyrillic_strings_v2').docs for s in json.loads(d)]
    assert strings
    assert sum(s in titles for s in strings) >= len(titles) // 2
