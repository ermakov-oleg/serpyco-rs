"""What the `codec` fuzz target checks for every input, see `check`."""

import datetime
import enum
import json
import uuid
from dataclasses import dataclass, field, fields, is_dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

import msgspec
from serpyco_rs import JSON, MSGPACK, DecodeError, SchemaValidationError, Serializer, ValidationError
from serpyco_rs.metadata import Alias, Discriminator, Flatten, Max, MaxLength, Min, MinLength, OmitNone, Pattern


class Color(enum.Enum):
    RED = 'red'
    TWO = 2


class Point(TypedDict, total=False):
    x: int
    y: float


@dataclass(slots=True)
class Cat:
    type: Literal['cat']
    lives: int
    name: Annotated[str | None, Alias('имя')] = None


@dataclass
class Dog:
    type: Literal['dog']
    friends: list['Animal'] = field(default_factory=list)


Animal = Annotated[Cat | Dog, Discriminator('type')]


@dataclass(slots=True)
class Scalars:
    bool_: bool | None = None
    int_: Annotated[int, Min(-5)] | None = None
    float_: Annotated[float, Max(1e300)] | None = None
    str_: Annotated[str, MinLength(1), MaxLength(200)] | None = None
    pattern: Annotated[str, Pattern('^[a-zа-я]+$')] | None = None
    decimal: Decimal | None = None
    uuid_: uuid.UUID | None = None
    date_: datetime.date | None = None
    time_: datetime.time | None = None
    datetime_: datetime.datetime | None = None
    enum_: Color | None = None
    literal: Literal['a', 1, True] | None = None


@dataclass(frozen=True)
class Flat:
    point: Annotated[Point, Flatten]
    extra: Annotated[dict[str, Any], Flatten]
    tags: Annotated[list[str], MinLength(1), MaxLength(5)]


UTC3 = datetime.timezone(datetime.timedelta(hours=3))
ID = uuid.UUID('12345678-1234-5678-1234-567812345678')

# Each type with a value to start from.
TYPES: list[tuple[Any, Any]] = [
    (Any, {'a': [1, -1.5, 'я', '\U0001f600', None, True, 2**64 - 1], 'b\n"\\': {}}),
    (
        Annotated[Scalars, OmitNone],
        Scalars(
            bool_=True,
            int_=1,
            float_=0.5,
            str_='é',
            pattern='aя',
            decimal=Decimal('1.50'),
            uuid_=ID,
            date_=datetime.date(2024, 2, 29),
            time_=datetime.time(10, 20, 30, 123456, UTC3),
            datetime_=datetime.datetime(2024, 2, 29, 10, 20, 30, tzinfo=datetime.timezone.utc),
            enum_=Color.RED,
            literal=1,
        ),
    ),
    (Animal, Dog('dog', [Cat('cat', 9, 'Ю'), Dog('dog')])),
    (list[Point | int | str | float | None], [{'x': 1, 'y': 2.5}, 1, 'a', 1.5, None]),
    (tuple[Decimal | str, list[bool], dict[str, uuid.UUID]], (Decimal(1), [True], {'a': ID})),
    (dict[int, tuple[int, ...]], {-3: (1, 2), 7: ()}),
    (dict[Color, bytes | None], {Color.RED: b'\xff', Color.TWO: None}),
    (Flat, Flat({'x': 1}, {'z': [1.5]}, ['a'])),
    (list[list[int] | list[str] | dict[str, int] | Point], [[1], ['a'], {'b': 2}, {'x': 1, 'y': 0.5}]),
]
CODECS = [JSON, MSGPACK]
ANY = Serializer(Any)
SERIALIZERS = [Serializer(t) for t, _ in TYPES]
# Not None: that is a value too.
REJECTED = object()


def check(data: bytes) -> None:
    """The first byte picks the type and the codec, the rest is the document."""
    if not data:
        return
    codec = CODECS[data[0] % 2]
    serializer = SERIALIZERS[(data[0] >> 1) % len(TYPES)]
    document = data[1:]

    _check_any(document, codec)

    # What `load` returns survives a round trip.
    value = _load(serializer, document, codec)
    if value is not REJECTED:
        try:
            dumped = serializer.dump(value, codec=codec)
        except ValidationError as exc:
            # `1e999` loads as infinity, as in `json`.
            assert codec is JSON, exc
            assert 'NaN and Infinity' in str(exc), exc
            return
        reloaded = serializer.load(dumped, codec=codec)
        assert serializer.dump(reloaded, codec=codec) == dumped, (value, dumped)
        assert _plain(reloaded) == _plain(value), (value, reloaded)
        assert _check_any(dumped, codec), dumped


def _check_any(document: bytes, codec: Any) -> bool:
    """`Any` reads a document as another library does; False if it rejects it."""
    parsed = _load(ANY, document, codec)
    if parsed is REJECTED:
        return False
    reference = json.loads(document) if codec is JSON else msgspec.msgpack.decode(document, strict=False)
    assert repr(parsed) == repr(reference), (parsed, reference)
    return True


def _plain(value: Any) -> Any:
    """For a comparison stricter than `==` (types, NaN, -0.0, UTC offsets) that ignores the order of keys."""
    if is_dataclass(value):
        return type(value), [_plain(getattr(value, f.name)) for f in fields(value)]
    if isinstance(value, dict):
        return sorted((repr(k), _plain(v)) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return type(value), [_plain(v) for v in value]
    return repr(value)


def _load(serializer: Serializer[Any], document: bytes, codec: Any) -> Any:
    try:
        return serializer.load(document, codec=codec)
    except (SchemaValidationError, DecodeError, RecursionError) as exc:
        str(exc)  # the message is rendered lazily
        return REJECTED


def write_seeds() -> None:
    """Into the corpus directory of `cargo fuzz`."""
    corpus = Path(__file__).parent / 'corpus/codec'
    corpus.mkdir(parents=True, exist_ok=True)
    for i, (t, sample) in enumerate(TYPES):
        for j, codec in enumerate(CODECS):
            seed = corpus / f'seed-{i}-{j}'
            # Parallel jobs share the directory. JSON has no bytes.
            if seed.exists() or (codec is JSON and 'bytes' in repr(t)):
                continue
            seed.write_bytes(bytes([i << 1 | j]) + SERIALIZERS[i].dump(sample, codec=codec))
