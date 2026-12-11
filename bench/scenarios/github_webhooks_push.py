"""GitHub webhook `push` events, one event per document (octokit/webhooks examples, MIT)."""

from dataclasses import dataclass

from ._data import read_jsonl
from ._github_webhook_models import Commit, Committer, WebhookBase


@dataclass(kw_only=True)
class PushEvent(WebhookBase):
    ref: str
    before: str
    after: str
    created: bool
    deleted: bool
    forced: bool
    base_ref: str | None
    compare: str
    commits: list[Commit]
    head_commit: Commit | None
    pusher: Committer


ROOT = PushEvent
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'github_webhooks'


def payloads() -> list[bytes]:
    return read_jsonl('github_webhooks_push.jsonl.gz')
