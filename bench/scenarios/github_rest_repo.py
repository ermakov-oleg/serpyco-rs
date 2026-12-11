"""GitHub REST: GET /repos/{owner}/{repo}, FullRepository documents (OpenAPI examples, MIT)."""

from ._data import read_jsonl
from ._github_rest_models import FullRepository


ROOT = FullRepository
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'github_rest'


def payloads() -> list[bytes]:
    return read_jsonl('github_rest_repo.jsonl.gz')
