"""Wikidata lexeme models (Special:EntityData/L<id>.json, public schema, CC0)."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal

from serpyco_rs.metadata import Alias

from .wikidata_entities import Statement, Term


@dataclass
class Form:
    id: str
    representations: dict[str, Term]
    grammatical_features: Annotated[list[str], Alias('grammaticalFeatures')]
    claims: dict[str, list[Statement]] = field(default_factory=dict)


@dataclass
class Sense:
    id: str
    glosses: dict[str, Term]
    claims: dict[str, list[Statement]] = field(default_factory=dict)


@dataclass
class Lexeme:
    type: Literal['lexeme']
    id: str
    pageid: int
    ns: int
    title: str
    lastrevid: int
    modified: datetime
    lemmas: dict[str, Term]
    lexical_category: Annotated[str, Alias('lexicalCategory')]
    language: str
    claims: dict[str, list[Statement]] = field(default_factory=dict)
    forms: list[Form] = field(default_factory=list)
    senses: list[Sense] = field(default_factory=list)


@dataclass
class LexemesResponse:
    entities: dict[str, Lexeme]
