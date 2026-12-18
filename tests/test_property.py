"""Property-based tests (#342): generated schemas and values, checked on the dict path and every codec.

Each strategy draws a `Shape`: a type annotation plus a strategy for values of that type. Leaves stay
inside what the target path can round-trip (see `_leaves`); anything outside is a separate,
example-based test, not a property.
"""

import contextlib
import dataclasses
import datetime
import enum
import functools
import itertools
import math
import operator
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal, Union

import pytest
from hypothesis import given, note, strategies as st
from serpyco_rs import MSGPACK, Codec, DecodeError, Serializer, ValidationError
from serpyco_rs.metadata import Alias, Discriminator

from tests._codecs import JSON, dump_any, load_any, parametrize_codec, parametrize_codec_or_dict


class Color(enum.Enum):
    RED = 'red'
    GREEN = 'зелёный'


class Level(enum.Enum):
    LOW = 1
    HIGH = 2


@dataclasses.dataclass(frozen=True)
class Shape:
    annotation: Any
    values: st.SearchStrategy[Any] = dataclasses.field(repr=False)


_class_ids = itertools.count()

# MessagePack integers are i64/u64; JSON and the dict path take any Python int.
_MSGPACK_INTS = st.integers(-(2**63), 2**64 - 1)

# Surrogates cannot be encoded as UTF-8, so only the dict path round-trips them.
_CODEC_TEXT = st.characters(exclude_categories=['Cs'])

# Lengths past 128 bytes cross the per-block scan in the str builder (#341).
_text_lengths = {'min_size': 0, 'max_size': 150}

# UTC offsets of whole seconds: what `datetime.timezone` keeps and ISO 8601 can write.
_offsets = st.integers(-(24 * 3600 - 1), 24 * 3600 - 1).map(lambda s: datetime.timezone(datetime.timedelta(seconds=s)))


def _leaves(codec: Codec | None) -> list[Shape]:
    text = st.text(_CODEC_TEXT if codec is not None else st.characters(), **_text_lengths)
    leaves = [
        Shape(int, _MSGPACK_INTS if codec is MSGPACK else st.integers()),
        Shape(float, st.floats(allow_nan=codec is not JSON, allow_infinity=codec is not JSON)),
        Shape(bool, st.booleans()),
        Shape(str, text),
        Shape(Decimal, st.decimals()),
        Shape(uuid.UUID, st.uuids()),
        Shape(datetime.datetime, st.datetimes(timezones=st.none() | _offsets)),
        Shape(datetime.date, st.dates()),
        Shape(datetime.time, st.times()),
        Shape(Color, st.sampled_from(Color)),
        Shape(Level, st.sampled_from(Level)),
        Shape(Literal['a', 'б', 7], st.sampled_from(['a', 'б', 7])),
        # Members that differ on the wire, so a load can pick the member back.
        Shape(int | str, (_MSGPACK_INTS if codec is MSGPACK else st.integers()) | text),
    ]
    if codec is not JSON:
        leaves.append(Shape(bytes, st.binary(max_size=40)))
    return leaves


def _new_name() -> str:
    return f'Gen{next(_class_ids)}'


@st.composite
def _dataclass(draw: st.DrawFn, children: st.SearchStrategy[Shape], tag: str | None = None) -> Shape:
    shapes = draw(st.lists(children, max_size=5))
    # Distinct wire names, non-ASCII included; a repeated one is #343.
    wire_names = draw(
        st.lists(st.text(_CODEC_TEXT, min_size=1, max_size=8), min_size=len(shapes), max_size=len(shapes), unique=True)
    )
    fields: list[tuple[str, Any]] = []
    values: dict[str, st.SearchStrategy[Any]] = {}
    if tag is not None:
        fields.append(('kind', Literal[tag]))
        values['kind'] = st.just(tag)
        wire_names = [n for n in wire_names if n != 'kind']
    for i, (shape, wire_name) in enumerate(zip(shapes, wire_names)):
        fields.append((f'f{i}', Annotated[shape.annotation, Alias(wire_name)]))
        values[f'f{i}'] = shape.values
    cls = dataclasses.make_dataclass(_new_name(), fields)
    return Shape(cls, st.builds(cls, **values))


@st.composite
def _tagged_union(draw: st.DrawFn, children: st.SearchStrategy[Shape]) -> Shape:
    count = draw(st.integers(2, 3))
    variants = [draw(_dataclass(children, tag=f'k{i}')) for i in range(count)]
    annotation = Annotated[functools.reduce(operator.or_, (v.annotation for v in variants)), Discriminator('kind')]
    return Shape(annotation, st.one_of([v.values for v in variants]))


def _containers(codec: Codec | None):
    text = st.text(_CODEC_TEXT if codec is not None else st.characters(), max_size=10)
    ints = _MSGPACK_INTS if codec is MSGPACK else st.integers()

    def extend(children: st.SearchStrategy[Shape]) -> st.SearchStrategy[Shape]:
        return st.one_of(
            children.map(lambda s: Shape(list[s.annotation], st.lists(s.values, max_size=4))),
            children.map(lambda s: Shape(tuple[s.annotation, ...], st.lists(s.values, max_size=4).map(tuple))),
            children.map(lambda s: Shape(dict[str, s.annotation], st.dictionaries(text, s.values, max_size=4))),
            # Strings in JSON, ints in MessagePack (#350).
            children.map(lambda s: Shape(dict[int, s.annotation], st.dictionaries(ints, s.values, max_size=4))),
            children.map(lambda s: Shape(s.annotation | None, st.none() | s.values)),
            st.tuples(children, children).map(
                lambda p: Shape(tuple[p[0].annotation, p[1].annotation], st.tuples(p[0].values, p[1].values))
            ),
            _dataclass(children),
            _tagged_union(children),
        )

    return extend


def shapes(codec: Codec | None) -> st.SearchStrategy[Shape]:
    return st.recursive(st.sampled_from(_leaves(codec)), _containers(codec), max_leaves=12)


def assert_same(actual: Any, expected: Any, path: str = '$') -> None:
    """Equality that `==` is too lax for: exact types, -0.0, NaN, Decimal digits and UTC offsets."""
    assert type(actual) is type(expected), f'{path}: {type(actual).__name__} != {type(expected).__name__}'
    if isinstance(expected, float):
        if math.isnan(expected):
            assert math.isnan(actual), f'{path}: {actual!r} != nan'
        else:
            assert actual == expected and math.copysign(1, actual) == math.copysign(1, expected), (
                f'{path}: {actual!r} != {expected!r}'
            )
    elif isinstance(expected, Decimal):
        assert str(actual) == str(expected), f'{path}: {actual!r} != {expected!r}'
    elif isinstance(expected, (datetime.datetime, datetime.time)):
        assert actual == expected and actual.utcoffset() == expected.utcoffset(), f'{path}: {actual!r} != {expected!r}'
    elif dataclasses.is_dataclass(expected):
        for f in dataclasses.fields(expected):
            assert_same(getattr(actual, f.name), getattr(expected, f.name), f'{path}.{f.name}')
    elif isinstance(expected, (list, tuple)):
        assert len(actual) == len(expected), f'{path}: length {len(actual)} != {len(expected)}'
        for i, (a, e) in enumerate(zip(actual, expected)):
            assert_same(a, e, f'{path}[{i}]')
    elif isinstance(expected, dict):
        assert list(actual) == list(expected), f'{path}: keys {list(actual)!r} != {list(expected)!r}'
        for k in expected:
            assert_same(actual[k], expected[k], f'{path}[{k!r}]')
    else:
        assert actual == expected, f'{path}: {actual!r} != {expected!r}'


def _as_wire(value: Any, codec: Codec) -> Any:
    """A dict-path dump as a codec carries it: one array type, and in JSON every map key a string."""
    if isinstance(value, (list, tuple)):
        return [_as_wire(v, codec) for v in value]
    if isinstance(value, dict):
        return {str(k) if codec is JSON and not isinstance(k, str) else k: _as_wire(v, codec) for k, v in value.items()}
    return value


@st.composite
def shape_and_value(draw: st.DrawFn, codec: Codec | None) -> tuple[Shape, Any]:
    shape = draw(shapes(codec))
    value = draw(shape.values)
    note(f'annotation: {shape.annotation!r}')
    return shape, value


@parametrize_codec_or_dict
@given(data=st.data())
def test_round_trip(codec: Codec | None, data: st.DataObject) -> None:
    shape, value = data.draw(shape_and_value(codec))
    serializer = Serializer(shape.annotation, codec=codec)
    assert_same(serializer.load(serializer.dump(value)), value)


@parametrize_codec
@given(data=st.data())
def test_codec_matches_dict_path(codec: Codec, data: st.DataObject) -> None:
    shape, value = data.draw(shape_and_value(codec))
    by_dict = Serializer(shape.annotation).dump(value)
    by_codec = Serializer(shape.annotation, codec=codec)
    assert_same(load_any(codec, by_codec.dump(value)), _as_wire(by_dict, codec))
    assert_same(by_codec.load(dump_any(codec, by_dict)), value)


_INTERESTING_BYTES = st.sampled_from(b'\x00\x01\x7f\x80\x90\xa0\xc0\xc1\xc4\xd9\xdc\xdd\xde\xdf\xff"\\{}[],:')


@st.composite
def _mutated(draw: st.DrawFn, raw: bytes) -> bytes:
    buf = bytearray(raw)
    for _ in range(draw(st.integers(1, 3))):
        at = draw(st.integers(0, len(buf)))
        op = draw(st.sampled_from(['truncate', 'flip', 'set', 'insert', 'delete']))
        if op == 'truncate':
            del buf[at:]
        elif op == 'insert':
            buf[at:at] = draw(st.binary(min_size=1, max_size=4) | _INTERESTING_BYTES.map(bytes.__call__))
        elif at < len(buf):
            if op == 'flip':
                buf[at] ^= 1 << draw(st.integers(0, 7))
            elif op == 'set':
                buf[at] = draw(_INTERESTING_BYTES)
            else:
                del buf[at : at + draw(st.integers(1, 4))]
    return bytes(buf)


@parametrize_codec
@given(data=st.data())
def test_load_of_corrupt_input_only_raises_validation_errors(codec: Codec, data: st.DataObject) -> None:
    shape, value = data.draw(shape_and_value(codec))
    serializer = Serializer(shape.annotation, codec=codec)
    raw = data.draw(_mutated(serializer.dump(value)) | st.binary(max_size=64), label='raw')
    with contextlib.suppress(ValidationError, DecodeError):
        serializer.load(raw)


@parametrize_codec
@given(data=st.data())
def test_load_of_another_schema_dump_only_raises_validation_errors(codec: Codec, data: st.DataObject) -> None:
    source, value = data.draw(shape_and_value(codec), label='source')
    target = data.draw(shapes(codec), label='target')
    raw = Serializer(source.annotation, codec=codec).dump(value)
    with contextlib.suppress(ValidationError, DecodeError):
        Serializer(target.annotation, codec=codec).load(raw)


# Cases the properties found, pinned with exact inputs.


@pytest.mark.parametrize('text', ['sNaN', 'NaN5', '-sNaN12', 'NaN'])
@parametrize_codec_or_dict
def test_decimal_nan_with_payload_round_trips(codec: Codec | None, text: str) -> None:
    serializer = Serializer(Decimal, codec=codec)
    assert str(serializer.load(serializer.dump(Decimal(text)))) == text


@pytest.mark.parametrize('text', ['sNaNx', 'NaN-1', 'ssNaN', 'NaN 5', 's', 'sNa'])
@parametrize_codec_or_dict
def test_decimal_load_rejects_near_nan_strings(codec: Codec | None, text: str) -> None:
    with pytest.raises(ValidationError):
        Serializer(Decimal, codec=codec).load(text if codec is None else dump_any(codec, text))


@parametrize_codec
@given(data=st.data())
def test_untagged_union_of_one_outer_type_picks_the_same_member_on_both_paths(
    codec: Codec, data: st.DataObject
) -> None:
    # Members told apart only by inner types: the dict path checks them only inside a union (#332).
    first, second = data.draw(shapes(codec)), data.draw(shapes(codec))
    annotation = Union[list[first.annotation], list[second.annotation]]
    value = data.draw(st.lists(second.values, max_size=3))
    by_dict = Serializer(annotation).dump(value)
    by_codec = Serializer(annotation, codec=codec).dump(value)
    assert_same(load_any(codec, by_codec), _as_wire(by_dict, codec))
    # Both paths share the pick, so check it apart from it: a value the first member rejects
    # on the codec path dumps as the second member alone dumps it.
    try:
        Serializer(list[first.annotation], codec=codec).dump(value)
    except ValidationError:
        alone = Serializer(list[second.annotation], codec=codec).dump(value)
        assert_same(load_any(codec, by_codec), load_any(codec, alone))
