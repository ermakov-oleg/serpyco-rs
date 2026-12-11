"""Query strings of the GitHub "search repositories" endpoint (https://docs.github.com/en/rest/search/search)."""

import random
from dataclasses import dataclass, field
from datetime import date
from enum import Enum

from . import QueryDict


class RepoSort(Enum):
    STARS = 'stars'
    FORKS = 'forks'
    HELP_WANTED = 'help-wanted-issues'
    UPDATED = 'updated'


class Order(Enum):
    DESC = 'desc'
    ASC = 'asc'


@dataclass
class RepoSearch:
    q: str
    sort: RepoSort | None = None
    order: Order = Order.DESC
    topics: list[str] = field(default_factory=list)
    created_after: date | None = None
    language: str | None = None
    min_stars: int | None = None
    archived: bool | None = None
    per_page: int = 30
    page: int = 1


ROOT = RepoSearch
SERIALIZER_KWARGS: dict = {}
KIND = 'final'
GROUP = 'query'
OPS = ('query_params',)

TERMS = ('http client', 'json parser', 'static site', 'cli framework', 'orm', 'web scraper', 'task queue', 'linter')
TOPICS = ('python', 'rust', 'serialization', 'performance', 'web', 'cli', 'async', 'database')
LANGUAGES = ('Python', 'Rust', 'Go', 'TypeScript', 'C++')


def queries() -> list[QueryDict]:
    rng = random.Random(313)
    out = []
    for _ in range(30):
        query: dict[str, list[str]] = {'q': [rng.choice(TERMS)]}
        if rng.random() < 0.6:
            query['sort'] = [rng.choice([s.value for s in RepoSort])]
        if rng.random() < 0.5:
            query['order'] = [rng.choice(['asc', 'desc'])]
        if rng.random() < 0.6:
            query['topics'] = rng.sample(TOPICS, rng.randint(1, 3))
        if rng.random() < 0.4:
            query['created_after'] = [f'{rng.randint(2015, 2024)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}']
        if rng.random() < 0.5:
            query['language'] = [rng.choice(LANGUAGES)]
        if rng.random() < 0.4:
            query['min_stars'] = [str(rng.choice([10, 100, 500, 1000, 5000]))]
        if rng.random() < 0.3:
            query['archived'] = [rng.choice(['true', 'false'])]
        if rng.random() < 0.5:
            query['per_page'] = [str(rng.choice([10, 30, 100]))]
        if rng.random() < 0.4:
            query['page'] = [str(rng.randint(1, 10))]
        out.append(QueryDict(query))
    return out


def payloads() -> list[bytes]:
    return []
