"""OpenAlex /works list responses: recent Russian works, a held-out language (OpenAlex API, CC0)."""

from ._data import read_jsonl
from ._openalex_models import WorksResponse


ROOT = WorksResponse
SERIALIZER_KWARGS: dict = {}
KIND = 'final'
GROUP = 'flat'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/openalex_ru.jsonl.gz')
