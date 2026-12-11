"""GitHub REST: GET /repos/{owner}/{repo}/pulls, pages of PullRequestSimple items (OpenAPI examples, MIT)."""

from ._data import read_jsonl
from ._github_rest_models import PullRequestSimple


ROOT = list[PullRequestSimple]
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'flat'


def payloads() -> list[bytes]:
    return read_jsonl('github_rest_pulls.jsonl.gz')
