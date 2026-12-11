"""OpenAlex /works list responses: Japanese and Chinese works (OpenAlex API, CC0)."""

from ._data import read_jsonl
from ._openalex_models import WorksResponse


ROOT = WorksResponse
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'flat'


def payloads() -> list[bytes]:
    return read_jsonl('openalex_works.jsonl.gz')
