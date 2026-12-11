"""GitHub REST: GET /repos/{owner}/{repo}/commits, pages of Commit items (OpenAPI examples, MIT)."""

from ._data import read_jsonl
from ._github_rest_models import Commit


ROOT = list[Commit]
SERIALIZER_KWARGS: dict = {}
KIND = 'dev'
GROUP = 'github_rest'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/github_rest_commits.jsonl.gz')
