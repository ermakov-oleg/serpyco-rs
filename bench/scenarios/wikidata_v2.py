"""Wikidata entities, second held-out set (Special:EntityData, CC0): a city, people, a river, a film, companies."""

from ._data import read_jsonl
from .wikidata_entities import EntitiesResponse


ROOT = EntitiesResponse
SERIALIZER_KWARGS: dict = {}
KIND = 'final'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/wikidata_v2.jsonl.gz')
