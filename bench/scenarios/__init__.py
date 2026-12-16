import importlib
import json
from dataclasses import dataclass
from typing import Any

from serpyco_rs import MSGPACK, Serializer


ALL_OPS = ('dict_load', 'dict_dump', 'json_load', 'json_dump', 'msgpack_load', 'msgpack_dump')

KINDS = ('train', 'dev', 'final')
GROUPS = ('flat', 'tagged', 'query', 'strings')

# Name -> kind ('train' | 'dev' | 'final'); the single source of scenario names.
SCENARIOS: dict[str, str] = {
    'github_rest_issues': 'train',
    'github_rest_pulls': 'train',
    'github_rest_repo': 'train',
    'github_rest_commits': 'dev',
    'github_webhooks_push': 'train',
    'github_webhooks_issues': 'train',
    'github_webhooks_pull_request': 'train',
    'adaptive_cards': 'train',
    'adaptive_cards_dev': 'dev',
    'stripe': 'train',
    'stripe_dev': 'dev',
    'openalex_works': 'train',
    'openalex_ru': 'dev',
    'wikidata_entities': 'dev',
    'listing_search': 'train',
    'search_query_params': 'train',
    'query_holdout': 'dev',
    'cyrillic_strings': 'dev',
    'openalex_ru_v2': 'final',
    'wikidata_v2': 'final',
    'wikidata_lexemes_ru': 'final',
    'cyrillic_strings_v2': 'final',
}


class QueryDict(dict[str, list[str]]):
    """Minimal multi-mapping: the only members `load_query_params` uses."""

    def getall(self, key: str) -> list[str]:
        return dict.__getitem__(self, key)

    def __getitem__(self, key: str) -> Any:  # type: ignore[override]
        # `getall` needs the full list, `[]` the last value (multidict semantics).
        return dict.__getitem__(self, key)[-1]


@dataclass(frozen=True)
class Scenario:
    name: str
    kind: str
    group: str
    ops: tuple[str, ...]
    serializer: Serializer[Any, Any]
    docs: list[bytes]
    queries: list[QueryDict]
    msgpack_docs: list[bytes]


def scenario_names(kind: str | None = None) -> list[str]:
    return [n for n, k in SCENARIOS.items() if kind is None or k == kind]


def load_scenario(name: str) -> Scenario:
    module = importlib.import_module(f'{__name__}.{name}')
    queries_fn = getattr(module, 'queries', None)
    queries = queries_fn() if queries_fn else []
    if module.KIND not in KINDS:
        raise ValueError(f'scenario {name!r}: KIND {module.KIND!r} is not one of {KINDS}')
    if module.KIND != SCENARIOS[name]:
        raise ValueError(f'scenario {name!r}: KIND {module.KIND!r} disagrees with registry {SCENARIOS[name]!r}')
    if module.GROUP not in GROUPS:
        raise ValueError(f'scenario {name!r}: GROUP {module.GROUP!r} is not one of {GROUPS}')
    docs = module.payloads()
    if not docs and not queries:
        raise ValueError(f'scenario {name!r} has neither documents nor queries')
    any_serializer: Serializer[Any, Any] = Serializer(Any)
    return Scenario(
        name=name,
        kind=module.KIND,
        group=module.GROUP,
        ops=getattr(module, 'OPS', ALL_OPS),
        serializer=Serializer(module.ROOT, **module.SERIALIZER_KWARGS),
        docs=docs,
        queries=queries,
        msgpack_docs=[any_serializer.dump(json.loads(d), codec=MSGPACK) for d in docs],
    )
