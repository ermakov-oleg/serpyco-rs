"""OpenAlex /works list responses, second held-out set: Russian works of 2022 (OpenAlex API, CC0)."""

from ._data import read_jsonl
from ._openalex_models import WorksResponse


ROOT = WorksResponse
SERIALIZER_KWARGS: dict = {}
KIND = 'final'
GROUP = 'flat'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/openalex_ru_v2.jsonl.gz')
