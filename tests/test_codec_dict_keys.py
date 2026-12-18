"""Dict keys that are not strings in Python: strings in JSON, which requires them, and the key's own
value in MessagePack. Load reads both back as the key type (#350)."""

import enum
from typing import Annotated, Any, Literal

import pytest
from serpyco_rs import JSON, MSGPACK, Codec, SchemaValidationError, Serializer, ValidationError
from serpyco_rs.metadata import Min

from tests._codecs import dump_any, load_any, parametrize_codec


class Level(enum.Enum):
    LOW = 1
    HIGH = 2


class Size(enum.IntEnum):
    S = 1
    M = 2


class Mixed(enum.Enum):
    ONE = 1
    TEXT = 'one'


CASES = [
    # annotation, value, JSON wire keys
    (dict[int, int], {1: 1, -2: 2, 0: 3}, {'1': 1, '-2': 2, '0': 3}),
    (dict[bool, int], {True: 1, False: 2}, {'true': 1, 'false': 2}),
    (dict[float, int], {1.5: 1, -0.0: 2, 1e300: 3}, {'1.5': 1, '-0.0': 2, '1e+300': 3}),
    (dict[Level, int], {Level.LOW: 1, Level.HIGH: 2}, {'1': 1, '2': 2}),
    (dict[Size, int], {Size.S: 1}, {'1': 1}),
    (dict[Mixed, int], {Mixed.ONE: 1, Mixed.TEXT: 2}, {'1': 1, 'one': 2}),
    (dict[Literal[1, 2], int], {1: 1, 2: 2}, {'1': 1, '2': 2}),
    (dict[Literal['a', 7], int], {'a': 1, 7: 2}, {'a': 1, '7': 2}),
]
CASE_IDS = ['int', 'bool', 'float', 'int-enum', 'IntEnum', 'mixed-enum', 'int-literal', 'mixed-literal']


def as_wire_value(key: Any) -> Any:
    return key.value if isinstance(key, enum.Enum) else key


@parametrize_codec
@pytest.mark.parametrize(('annotation', 'value', 'json_wire'), CASES, ids=CASE_IDS)
def test_non_str_keys_round_trip(codec: Codec, annotation: Any, value: Any, json_wire: Any) -> None:
    serializer = Serializer(annotation, codec=codec)
    raw = serializer.dump(value)
    if codec is JSON:
        assert load_any(codec, raw) == json_wire
    else:
        wire = load_any(codec, raw)
        assert wire == {as_wire_value(k): v for k, v in value.items()}
        assert [type(k) for k in wire] == [type(as_wire_value(k)) for k in value]
    loaded = serializer.load(raw)
    assert loaded == value
    assert [type(k) for k in loaded] == [type(k) for k in value]


def test_msgpack_writes_keys_as_values() -> None:
    assert Serializer(dict[int, int], codec=MSGPACK).dump({1: 2}) == b'\x81\x01\x02'
    assert Serializer(dict[bool, int], codec=MSGPACK).dump({True: 2}) == b'\x81\xc3\x02'


def test_json_big_int_key_round_trips() -> None:
    serializer = Serializer(dict[int, int], codec=JSON)
    value = {2**70: 1, -(2**70): 2}
    assert serializer.load(serializer.dump(value)) == value


def test_msgpack_big_int_key_is_out_of_range_like_a_value() -> None:
    with pytest.raises(ValidationError, match='out of range'):
        Serializer(dict[int, int], codec=MSGPACK).dump({2**70: 1})


@pytest.mark.parametrize('key', ['01', '+1', '1.0', ' 1', '1_000', '0x1', '', 'one', '-'])
def test_json_int_key_rejects_non_canonical_forms(key: str) -> None:
    with pytest.raises(SchemaValidationError) as e:
        Serializer(dict[int, int], codec=JSON).load(dump_any(JSON, {key: 1}))
    assert e.value.errors[0].instance_path == key


@pytest.mark.parametrize('key', ['True', '1', 'yes', ''])
def test_json_bool_key_accepts_only_true_and_false(key: str) -> None:
    with pytest.raises(SchemaValidationError):
        Serializer(dict[bool, int], codec=JSON).load(dump_any(JSON, {key: 1}))


@pytest.mark.parametrize('annotation', [dict[int, int], dict[bool, int], dict[Level, int]])
def test_msgpack_typed_key_rejects_its_string_form(annotation: Any) -> None:
    with pytest.raises(SchemaValidationError):
        Serializer(annotation, codec=MSGPACK).load(dump_any(MSGPACK, {'1': 1}))


@parametrize_codec
def test_int_key_constraints_apply(codec: Codec) -> None:
    serializer = Serializer(dict[Annotated[int, Min(0)], int], codec=codec)
    unchecked = Serializer(dict[int, int], codec=codec)
    assert serializer.load(unchecked.dump({3: 1})) == {3: 1}
    with pytest.raises(SchemaValidationError):
        serializer.load(unchecked.dump({-3: 1}))


@parametrize_codec
def test_enum_key_not_a_member(codec: Codec) -> None:
    with pytest.raises(SchemaValidationError):
        Serializer(dict[Level, int], codec=codec).load(Serializer(dict[int, int], codec=codec).dump({3: 1}))


@pytest.mark.parametrize('key', [b'\x90', b'\x80'], ids=['array', 'map'])
def test_any_msgpack_rejects_container_keys(key: bytes) -> None:
    with pytest.raises(ValidationError):
        load_any(MSGPACK, b'\x81' + key + b'\x01')
