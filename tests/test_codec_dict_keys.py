"""Dict keys that are not strings in Python are strings on the wire, and load reads them back (#350)."""

import enum
from typing import Annotated, Any, Literal

import pytest
from serpyco_rs import Codec, SchemaValidationError, Serializer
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


@parametrize_codec
@pytest.mark.parametrize(
    ('annotation', 'value', 'wire'),
    [
        (dict[int, int], {1: 1, -2: 2, 0: 3}, {'1': 1, '-2': 2, '0': 3}),
        (dict[int, int], {2**70: 1, -(2**70): 2}, {str(2**70): 1, str(-(2**70)): 2}),
        (dict[bool, int], {True: 1, False: 2}, {'true': 1, 'false': 2}),
        (dict[float, int], {1.5: 1, -0.0: 2, 1e300: 3}, {'1.5': 1, '-0.0': 2, '1e+300': 3}),
        (dict[Level, int], {Level.LOW: 1, Level.HIGH: 2}, {'1': 1, '2': 2}),
        (dict[Size, int], {Size.S: 1}, {'1': 1}),
        (dict[Mixed, int], {Mixed.ONE: 1, Mixed.TEXT: 2}, {'1': 1, 'one': 2}),
        (dict[Literal[1, 2], int], {1: 1, 2: 2}, {'1': 1, '2': 2}),
        (dict[Literal['a', 7], int], {'a': 1, 7: 2}, {'a': 1, '7': 2}),
    ],
    ids=['int', 'big-int', 'bool', 'float', 'int-enum', 'IntEnum', 'mixed-enum', 'int-literal', 'mixed-literal'],
)
def test_non_str_keys_round_trip(codec: Codec, annotation: Any, value: Any, wire: Any) -> None:
    serializer = Serializer(annotation, codec=codec)
    raw = serializer.dump(value)
    assert load_any(codec, raw) == wire
    loaded = serializer.load(raw)
    assert loaded == value
    assert [type(k) for k in loaded] == [type(k) for k in value]


@parametrize_codec
@pytest.mark.parametrize('key', ['01', '+1', '1.0', ' 1', '1_000', '0x1', '', 'one', '-'])
def test_int_key_rejects_non_canonical_forms(codec: Codec, key: str) -> None:
    with pytest.raises(SchemaValidationError) as e:
        Serializer(dict[int, int], codec=codec).load(dump_any(codec, {key: 1}))
    assert e.value.errors[0].instance_path == key


@parametrize_codec
@pytest.mark.parametrize('key', ['True', '1', 'yes', ''])
def test_bool_key_accepts_only_true_and_false(codec: Codec, key: str) -> None:
    with pytest.raises(SchemaValidationError):
        Serializer(dict[bool, int], codec=codec).load(dump_any(codec, {key: 1}))


@parametrize_codec
def test_int_key_constraints_apply_after_parsing(codec: Codec) -> None:
    serializer = Serializer(dict[Annotated[int, Min(0)], int], codec=codec)
    assert serializer.load(dump_any(codec, {'3': 1})) == {3: 1}
    with pytest.raises(SchemaValidationError) as e:
        serializer.load(dump_any(codec, {'-3': 1}))
    assert e.value.errors[0].instance_path == '-3'


@parametrize_codec
def test_enum_key_not_a_member(codec: Codec) -> None:
    with pytest.raises(SchemaValidationError):
        Serializer(dict[Level, int], codec=codec).load(dump_any(codec, {'3': 1}))
