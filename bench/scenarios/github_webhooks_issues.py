"""GitHub webhook `issues` events, one event per document, tagged by `action` (octokit/webhooks examples, MIT)."""

from dataclasses import dataclass
from typing import Annotated, Literal

from serpyco_rs.metadata import Discriminator

from ._data import read_jsonl
from ._github_webhook_models import ChangeFrom, Issue, Label, Milestone, Repository, User, WebhookBase


@dataclass(kw_only=True)
class IssuesEventBase(WebhookBase):
    issue: Issue


@dataclass(kw_only=True)
class IssueTransferredFrom:
    old_issue: Issue
    old_repository: Repository


@dataclass(kw_only=True)
class IssueTransferredTo:
    new_issue: Issue
    new_repository: Repository


@dataclass(kw_only=True)
class IssueEditChanges:
    title: ChangeFrom | None = None
    body: ChangeFrom | None = None


@dataclass(kw_only=True)
class IssuesOpened(IssuesEventBase):
    action: Literal['opened']
    changes: IssueTransferredFrom | None = None


@dataclass(kw_only=True)
class IssuesEdited(IssuesEventBase):
    action: Literal['edited']
    changes: IssueEditChanges
    label: Label | None = None


@dataclass(kw_only=True)
class IssuesTransferred(IssuesEventBase):
    action: Literal['transferred']
    changes: IssueTransferredTo


@dataclass(kw_only=True)
class IssuesLabeled(IssuesEventBase):
    action: Literal['labeled']
    label: Label | None = None


@dataclass(kw_only=True)
class IssuesUnlabeled(IssuesEventBase):
    action: Literal['unlabeled']
    label: Label | None = None


@dataclass(kw_only=True)
class IssuesAssigned(IssuesEventBase):
    action: Literal['assigned']
    assignee: User | None = None


@dataclass(kw_only=True)
class IssuesUnassigned(IssuesEventBase):
    action: Literal['unassigned']
    assignee: User | None = None


@dataclass(kw_only=True)
class IssuesMilestoned(IssuesEventBase):
    action: Literal['milestoned']
    milestone: Milestone


@dataclass(kw_only=True)
class IssuesDemilestoned(IssuesEventBase):
    action: Literal['demilestoned']
    milestone: Milestone | None = None


@dataclass(kw_only=True)
class IssuesClosed(IssuesEventBase):
    action: Literal['closed']


@dataclass(kw_only=True)
class IssuesReopened(IssuesEventBase):
    action: Literal['reopened']


@dataclass(kw_only=True)
class IssuesDeleted(IssuesEventBase):
    action: Literal['deleted']


@dataclass(kw_only=True)
class IssuesLocked(IssuesEventBase):
    action: Literal['locked']


@dataclass(kw_only=True)
class IssuesUnlocked(IssuesEventBase):
    action: Literal['unlocked']


@dataclass(kw_only=True)
class IssuesPinned(IssuesEventBase):
    action: Literal['pinned']


@dataclass(kw_only=True)
class IssuesUnpinned(IssuesEventBase):
    action: Literal['unpinned']


IssuesEvent = Annotated[
    IssuesOpened
    | IssuesEdited
    | IssuesTransferred
    | IssuesLabeled
    | IssuesUnlabeled
    | IssuesAssigned
    | IssuesUnassigned
    | IssuesMilestoned
    | IssuesDemilestoned
    | IssuesClosed
    | IssuesReopened
    | IssuesDeleted
    | IssuesLocked
    | IssuesUnlocked
    | IssuesPinned
    | IssuesUnpinned,
    Discriminator('action'),
]

ROOT = IssuesEvent
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'github_webhooks'


def payloads() -> list[bytes]:
    return read_jsonl('github_webhooks_issues.jsonl.gz')
