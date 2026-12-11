"""Generic real-estate listing models: a search response of offers with ~60 fields each.

The open enums mimic a field whose value set grows over time: `Enum | OpenEnumValue` is resolved as a whole
by `custom_type_resolver`, so the order of union members does not matter.
"""

import types
import typing
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Union
from uuid import UUID

from serpyco_rs import CustomType


class DealType(str, Enum):
    SALE = 'sale'
    RENT = 'rent'
    DAILY_RENT = 'daily_rent'


class PropertyType(str, Enum):
    FLAT = 'flat'
    ROOM = 'room'
    HOUSE = 'house'
    LAND = 'land'
    COMMERCIAL = 'commercial'
    GARAGE = 'garage'


class ListingStatus(str, Enum):
    ACTIVE = 'active'
    DRAFT = 'draft'
    ARCHIVED = 'archived'
    MODERATION = 'moderation'


class Renovation(str, Enum):
    NONE = 'none'
    COSMETIC = 'cosmetic'
    EURO = 'euro'
    DESIGNER = 'designer'


class AgentKind(str, Enum):
    OWNER = 'owner'
    AGENT = 'agent'
    DEVELOPER = 'developer'


@dataclass
class OpenEnumValue:
    """A value outside the enum known at the time of writing; dumps back unchanged."""

    value: str


class OpenEnumType(CustomType[Any, str]):
    def __init__(self, enum_cls: type[Enum]) -> None:
        self._enum_cls = enum_cls

    def serialize(self, value: Any) -> str:
        return value.value

    def deserialize(self, value: str) -> Any:
        try:
            return self._enum_cls(value)
        except ValueError:
            return OpenEnumValue(value)

    def get_json_schema(self) -> dict[str, Any]:
        return {'type': 'string'}


def open_enum_resolver(t: Any) -> OpenEnumType | None:
    if typing.get_origin(t) not in (Union, types.UnionType):
        return None
    args = typing.get_args(t)
    if OpenEnumValue not in args:
        return None
    return OpenEnumType(next(a for a in args if isinstance(a, type) and issubclass(a, Enum)))


@dataclass
class Geo:
    lat: float
    lon: float
    district_id: int | None = None


@dataclass
class Price:
    amount: int
    currency: str
    per_sqm: int | None = None
    mortgage_possible: bool | None = None


@dataclass
class Building:
    floors: int
    has_elevator: bool
    material: str | None = None
    entrances: int | None = None
    year: int | None = None


@dataclass
class Agent:
    name: str
    phone: str
    kind: AgentKind
    agency: str | None = None
    rating: float | None = None


@dataclass
class Photo:
    url: str
    width: int
    height: int
    is_main: bool
    caption: str | None = None


@dataclass
class Offer:
    id: int
    uuid: UUID
    external_id: str
    slug: str
    title: str
    description: str
    deal_type: DealType | OpenEnumValue
    property_type: PropertyType | OpenEnumValue
    status: ListingStatus | OpenEnumValue
    renovation: Renovation | OpenEnumValue
    rooms: int
    floor: int
    floors_total: int
    total_area: float
    living_area: float
    price: Price
    geo: Geo
    building: Building
    agent: Agent
    photos: list[Photo]
    tags: list[str]
    created_at: datetime
    updated_at: datetime
    url: str
    city: str
    district: str
    street: str
    house: str
    address: str
    contact_name: str
    contact_phone: str
    is_new_building: bool
    has_balcony: bool
    is_verified: bool
    views_count: int
    favorites_count: int
    photos_count: int
    published_at: datetime | None = None
    available_from: date | None = None
    deposit: Decimal | None = None
    amenities: list[str] | None = None
    documents: list[str] | None = None
    old_price: Price | None = None
    owner: Agent | None = None
    year_built: int | None = None
    ceiling_height_cm: int | None = None
    version: int | None = None
    is_apartments: bool | None = None
    is_exclusive: bool | None = None
    is_pet_friendly: bool | None = None
    layout_comment: str | None = None
    building_name: str | None = None
    flat_number: str | None = None
    subway_note: str | None = None
    video_url: str | None = None
    virtual_tour_url: str | None = None
    parking_info: str | None = None
    heating_type: str | None = None
    window_view: str | None = None
    balcony_type: str | None = None


@dataclass
class SearchResponse:
    offers: list[Offer]
    total_count: int
    page: int
    page_size: int
    has_next: bool
    took_ms: int
