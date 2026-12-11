"""Query strings of the GitHub "list repository issues" endpoint (https://docs.github.com/en/rest/issues/issues)."""

import random
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from . import QueryDict


class State(Enum):
    OPEN = 'open'
    CLOSED = 'closed'
    ALL = 'all'


class Sort(Enum):
    CREATED = 'created'
    UPDATED = 'updated'
    COMMENTS = 'comments'


class Direction(Enum):
    ASC = 'asc'
    DESC = 'desc'


@dataclass
class IssueFilters:
    state: State = State.OPEN
    labels: list[str] = field(default_factory=list)
    sort: Sort = Sort.CREATED
    direction: Direction = Direction.DESC
    since: datetime | None = None
    per_page: int = 30
    page: int = 1
    assignee: str | None = None


ROOT = IssueFilters
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'query'
OPS = ('query_params',)

LABELS = ('bug', 'enhancement', 'good first issue', 'help wanted', 'documentation', 'question', 'needs-triage')
ASSIGNEES = ('octocat', 'hubot', 'monalisa', 'defunkt', 'mojombo')


def queries() -> list[QueryDict]:
    rng = random.Random(313)
    out = []
    for _ in range(40):
        query: dict[str, list[str]] = {}
        if rng.random() < 0.8:
            query['state'] = [rng.choice(['open', 'closed', 'all'])]
        if rng.random() < 0.7:
            query['labels'] = rng.sample(LABELS, rng.randint(1, 4))
        if rng.random() < 0.6:
            query['sort'] = [rng.choice(['created', 'updated', 'comments'])]
        if rng.random() < 0.6:
            query['direction'] = [rng.choice(['asc', 'desc'])]
        if rng.random() < 0.4:
            query['since'] = [f'{rng.randint(2019, 2024)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}T00:00:00Z']
        if rng.random() < 0.7:
            query['per_page'] = [str(rng.choice([10, 30, 50, 100]))]
        if rng.random() < 0.6:
            query['page'] = [str(rng.randint(1, 20))]
        if rng.random() < 0.3:
            query['assignee'] = [rng.choice(ASSIGNEES)]
        out.append(QueryDict(query))
    return out


def payloads() -> list[bytes]:
    return []
