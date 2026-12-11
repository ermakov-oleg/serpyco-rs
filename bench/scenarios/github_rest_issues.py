"""GitHub REST: GET /repos/{owner}/{repo}/issues, pages of Issue items (OpenAPI examples, MIT)."""

from ._data import read_jsonl
from ._github_rest_models import Issue


ROOT = list[Issue]
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'github_rest'


def payloads() -> list[bytes]:
    return read_jsonl('github_rest_issues.jsonl.gz')
