"""Wikidata entities (Special:EntityData, CC0): Russian writers, cities and a chemical compound, 36 languages."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal

from serpyco_rs.metadata import Alias, Discriminator

from ._data import read_jsonl


class SnakType(Enum):
    VALUE = 'value'
    SOMEVALUE = 'somevalue'
    NOVALUE = 'novalue'


class Rank(Enum):
    PREFERRED = 'preferred'
    NORMAL = 'normal'
    DEPRECATED = 'deprecated'


class DataType(Enum):
    WIKIBASE_ITEM = 'wikibase-item'
    WIKIBASE_PROPERTY = 'wikibase-property'
    WIKIBASE_LEXEME = 'wikibase-lexeme'
    WIKIBASE_FORM = 'wikibase-form'
    WIKIBASE_SENSE = 'wikibase-sense'
    EXTERNAL_ID = 'external-id'
    STRING = 'string'
    URL = 'url'
    TIME = 'time'
    QUANTITY = 'quantity'
    MONOLINGUALTEXT = 'monolingualtext'
    COMMONS_MEDIA = 'commonsMedia'
    GLOBE_COORDINATE = 'globe-coordinate'
    GEO_SHAPE = 'geo-shape'
    TABULAR_DATA = 'tabular-data'
    MATH = 'math'
    MUSICAL_NOTATION = 'musical-notation'
    ENTITY_SCHEMA = 'entity-schema'


@dataclass
class EntityId:
    entity_type: Annotated[str, Alias('entity-type')]
    id: str
    numeric_id: Annotated[int | None, Alias('numeric-id')] = None


@dataclass
class Time:
    time: str  # '+1828-09-09T00:00:00Z': signed year, '-00-00' for low precision; not ISO-parseable
    timezone: int
    before: int
    after: int
    precision: int
    calendarmodel: str


@dataclass
class Quantity:
    amount: Decimal
    unit: str
    upper_bound: Annotated[Decimal | None, Alias('upperBound')] = None
    lower_bound: Annotated[Decimal | None, Alias('lowerBound')] = None


@dataclass
class MonolingualText:
    text: str
    language: str


@dataclass
class GlobeCoordinate:
    latitude: float
    longitude: float
    globe: str
    altitude: float | None = None
    precision: float | None = None


@dataclass
class StringValue:
    type: Literal['string']
    value: str


@dataclass
class EntityIdValue:
    type: Literal['wikibase-entityid']
    value: EntityId


@dataclass
class TimeValue:
    type: Literal['time']
    value: Time


@dataclass
class QuantityValue:
    type: Literal['quantity']
    value: Quantity


@dataclass
class MonolingualTextValue:
    type: Literal['monolingualtext']
    value: MonolingualText


@dataclass
class GlobeCoordinateValue:
    type: Literal['globecoordinate']
    value: GlobeCoordinate


DataValue = Annotated[
    StringValue | EntityIdValue | TimeValue | QuantityValue | MonolingualTextValue | GlobeCoordinateValue,
    Discriminator('type'),
]


@dataclass
class Snak:
    snaktype: SnakType
    property: str
    datatype: DataType
    hash: str | None = None
    datavalue: DataValue | None = None


@dataclass
class Reference:
    hash: str
    snaks: dict[str, list[Snak]]
    snaks_order: Annotated[list[str], Alias('snaks-order')]


@dataclass
class Statement:
    mainsnak: Snak
    type: Literal['statement']
    id: str
    rank: Rank
    qualifiers: dict[str, list[Snak]] | None = None
    qualifiers_order: Annotated[list[str] | None, Alias('qualifiers-order')] = None
    references: list[Reference] | None = None


@dataclass
class Term:
    language: str
    value: str


@dataclass
class Sitelink:
    site: str
    title: str
    badges: list[str] = field(default_factory=list)
    url: str | None = None


@dataclass
class Entity:
    type: Literal['item']
    id: str
    pageid: int
    ns: int
    title: str
    lastrevid: int
    modified: datetime
    labels: dict[str, Term] = field(default_factory=dict)
    descriptions: dict[str, Term] = field(default_factory=dict)
    aliases: dict[str, list[Term]] = field(default_factory=dict)
    claims: dict[str, list[Statement]] = field(default_factory=dict)
    sitelinks: dict[str, Sitelink] = field(default_factory=dict)


@dataclass
class EntitiesResponse:
    entities: dict[str, Entity]
    success: int | None = None


ROOT = EntitiesResponse
SERIALIZER_KWARGS: dict = {}
KIND = 'dev'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/wikidata_entities.jsonl.gz')
