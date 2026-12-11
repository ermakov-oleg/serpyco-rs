"""GitHub webhook `pull_request` events, one event per document, tagged by `action` (octokit/webhooks examples, MIT)."""

from dataclasses import dataclass
from typing import Annotated, Literal

from serpyco_rs.metadata import Discriminator

from ._data import read_jsonl
from ._github_webhook_models import Label, PullRequest, Team, User, WebhookBase


@dataclass(kw_only=True)
class PullRequestEventBase(WebhookBase):
    number: int
    pull_request: PullRequest


@dataclass(kw_only=True)
class PrOpened(PullRequestEventBase):
    action: Literal['opened']


@dataclass(kw_only=True)
class PrClosed(PullRequestEventBase):
    action: Literal['closed']


@dataclass(kw_only=True)
class PrReopened(PullRequestEventBase):
    action: Literal['reopened']


@dataclass(kw_only=True)
class PrSynchronize(PullRequestEventBase):
    action: Literal['synchronize']
    before: str
    after: str


@dataclass(kw_only=True)
class PrAssigned(PullRequestEventBase):
    action: Literal['assigned']
    assignee: User | None = None


@dataclass(kw_only=True)
class PrUnassigned(PullRequestEventBase):
    action: Literal['unassigned']
    assignee: User | None = None


@dataclass(kw_only=True)
class PrLabeled(PullRequestEventBase):
    action: Literal['labeled']
    label: Label | None = None


@dataclass(kw_only=True)
class PrUnlabeled(PullRequestEventBase):
    action: Literal['unlabeled']
    label: Label | None = None


@dataclass(kw_only=True)
class PrReviewRequested(PullRequestEventBase):
    action: Literal['review_requested']
    requested_reviewer: User | None = None
    requested_team: Team | None = None


@dataclass(kw_only=True)
class PrReviewRequestRemoved(PullRequestEventBase):
    action: Literal['review_request_removed']
    requested_reviewer: User | None = None
    requested_team: Team | None = None


@dataclass(kw_only=True)
class PrLocked(PullRequestEventBase):
    action: Literal['locked']


@dataclass(kw_only=True)
class PrUnlocked(PullRequestEventBase):
    action: Literal['unlocked']


@dataclass(kw_only=True)
class PrConvertedToDraft(PullRequestEventBase):
    action: Literal['converted_to_draft']


@dataclass(kw_only=True)
class PrReadyForReview(PullRequestEventBase):
    action: Literal['ready_for_review']


PullRequestEvent = Annotated[
    PrOpened
    | PrClosed
    | PrReopened
    | PrSynchronize
    | PrAssigned
    | PrUnassigned
    | PrLabeled
    | PrUnlabeled
    | PrReviewRequested
    | PrReviewRequestRemoved
    | PrLocked
    | PrUnlocked
    | PrConvertedToDraft
    | PrReadyForReview,
    Discriminator('action'),
]

ROOT = PullRequestEvent
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'github_webhooks'


def payloads() -> list[bytes]:
    return read_jsonl('github_webhooks_pull_request.jsonl.gz')
