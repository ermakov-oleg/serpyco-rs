"""Dict keys that are not strings in Python: strings in JSON, which requires them, and the key's own
value in MessagePack. Load reads both back as the key type (#350)."""

import enum
import sys
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Optional, Union

import pytest
from serpyco_rs import JSON, MSGPACK, Codec, SchemaValidationError, Serializer, ValidationError
from serpyco_rs.metadata import CustomEncoder, Min, post_load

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


class Ratio(enum.Enum):
    HALF = 0.5


class TrueOrText(enum.Enum):
    YES = True
    TEXT = 'true'


class HalfOrText(enum.Enum):
    HALF = 0.5
    TEXT = '0.5'


class HalfOrPadded(enum.Enum):
    HALF = 0.5
    TEXT = '0.50'


@dataclass
class Model:
    a: int


MSGPACK_ONLY_CASES = [
    (dict[Any, int], {2: 2, 'a': 3, True: 4}, {2: 2, 'a': 3, True: 4}),
    (dict[Union[int, str], int], {1: 2, 'a': 3}, {1: 2, 'a': 3}),
    (dict[Optional[int], int], {1: 2, None: 3}, {1: 2, None: 3}),
    # A custom encoder dumps to an int key and loads it back with `str`.
    (dict[Annotated[str, CustomEncoder(serialize=len, deserialize=str)], int], {'abc': 1}, {'3': 1}),
    (Union[dict[str, int], dict[int, int]], {1: 2}, {1: 2}),
    (Union[Model, dict[int, int]], {1: 2}, {1: 2}),
]


@pytest.mark.parametrize(
    ('annotation', 'value', 'expected'),
    MSGPACK_ONLY_CASES,
    ids=['any', 'union', 'optional', 'custom', 'dict-union', 'model-union'],
)
def test_msgpack_reads_back_any_key_it_writes(annotation: Any, value: Any, expected: Any) -> None:
    serializer = Serializer(annotation, codec=MSGPACK)
    assert serializer.load(serializer.dump(value)) == expected


@parametrize_codec
@pytest.mark.parametrize(
    ('annotation', 'value'),
    [(dict[Literal[True, False], int], {True: 1, False: 2}), (dict[Ratio, int], {Ratio.HALF: 1})],
    ids=['bool-literal', 'float-enum'],
)
def test_bool_and_float_member_keys_round_trip(codec: Codec, annotation: Any, value: Any) -> None:
    serializer = Serializer(annotation, codec=codec)
    assert serializer.load(serializer.dump(value)) == value


@pytest.mark.parametrize(
    ('annotation', 'key'),
    [
        (dict[Literal['1', 1], int], 1),
        (dict[TrueOrText, int], TrueOrText.YES),
        (dict[HalfOrText, int], HalfOrText.HALF),
    ],
    ids=['int', 'bool', 'float'],
)
def test_json_refuses_keys_it_cannot_tell_apart(annotation: Any, key: Any) -> None:
    serializer = Serializer(annotation, codec=JSON)
    with pytest.raises(ValidationError, match='cannot round-trip through JSON'):
        serializer.dump({key: 1})
    with pytest.raises(ValidationError, match='cannot round-trip through JSON'):
        serializer.load(b'{"x":1}')
    assert serializer.dump({}) == b'{}'


def test_msgpack_takes_keys_json_cannot_tell_apart() -> None:
    serializer = Serializer(dict[Literal['1', 1], int], codec=MSGPACK)
    assert serializer.load(serializer.dump({'1': 1, 1: 2})) == {'1': 1, 1: 2}


@pytest.mark.skipif(sys.get_int_max_str_digits() == 0, reason='no int digit limit')
def test_json_int_key_past_the_digit_limit_is_a_schema_error() -> None:
    key = '1' * (sys.get_int_max_str_digits() + 1)
    with pytest.raises(SchemaValidationError):
        Serializer(dict[int, int], codec=JSON).load(dump_any(JSON, {key: 1}))
    serializer = Serializer(dict[Literal[1, 'x'], int], codec=JSON)
    with pytest.raises(SchemaValidationError):
        serializer.load(dump_any(JSON, {key: 1}))


@parametrize_codec
@pytest.mark.parametrize(
    ('annotation', 'value'),
    [
        (dict[Literal[1, '2'], int], {1: 1, '2': 2}),
        (dict[Literal[True, 'false'], int], {True: 1, 'false': 2}),
        (dict[HalfOrPadded, int], {HalfOrPadded.HALF: 1, HalfOrPadded.TEXT: 2}),
        (dict[Literal[1, 'x'], int], {1: 1, 'x': 2}),
        (dict[Annotated[int, post_load(lambda v: v)], int], {1: 2}),
        (dict[Annotated[Literal[1, 'x'], post_load(lambda v: v)], int], {1: 1, 'x': 2}),
        (dict[Optional[Literal[1, 'x']], int], {1: 1, 'x': 2}),
    ],
    ids=['int-str', 'bool-str', 'float-str', 'mixed', 'post-load-int', 'post-load-literal', 'optional-literal'],
)
def test_mixed_and_wrapped_keys_round_trip(codec: Codec, annotation: Any, value: Any) -> None:
    serializer = Serializer(annotation, codec=codec)
    assert serializer.load(serializer.dump(value)) == value


@pytest.mark.parametrize(
    'annotation',
    [dict[Optional[Literal[1, '1']], int], dict[Annotated[Literal[1, '1'], post_load(lambda v: v)], int]],
    ids=['optional', 'post-load'],
)
def test_json_refuses_wrapped_ambiguous_keys(annotation: Any) -> None:
    with pytest.raises(ValidationError, match='cannot round-trip through JSON'):
        Serializer(annotation, codec=JSON).dump({1: 2})


def test_ambiguous_json_keys_let_a_union_try_its_other_members() -> None:
    serializer = Serializer(Union[dict[Literal[1, '1'], int], dict[str, int]], codec=JSON)
    assert serializer.dump({'ok': 2}) == b'{"ok":2}'
    assert serializer.load(b'{"ok":2}') == {'ok': 2}


def test_msgpack_key_errors_name_the_key_as_sent() -> None:
    with pytest.raises(SchemaValidationError) as e:
        Serializer(dict[Level, int], codec=MSGPACK).load(Serializer(dict[int, int], codec=MSGPACK).dump({3: 1}))
    assert e.value.errors[0].instance_path == '3'
    with pytest.raises(SchemaValidationError) as e:
        Serializer(dict[Level, int], codec=MSGPACK).load(Serializer(dict[int, str], codec=MSGPACK).dump({1: 'x'}))
    assert e.value.errors[0].instance_path == '1'


def test_msgpack_any_none_and_bytes_keys_round_trip() -> None:
    serializer = Serializer(Any, codec=MSGPACK)
    assert serializer.load(serializer.dump({None: 1, b'k': 2})) == {None: 1, b'k': 2}


def test_msgpack_str_key_given_an_int_is_a_schema_error() -> None:
    with pytest.raises(SchemaValidationError):
        Serializer(dict[str, int], codec=MSGPACK).load(Serializer(dict[int, int], codec=MSGPACK).dump({1: 2}))


def test_json_key_wrapper_runs_once_on_the_member_the_key_spells() -> None:
    calls = []

    def check(value: HalfOrPadded) -> HalfOrPadded:
        calls.append(value)
        if value is HalfOrPadded.TEXT:
            raise ValueError('no text')
        return value

    serializer = Serializer(dict[Annotated[HalfOrPadded, post_load(check)], int], codec=JSON)
    with pytest.raises(ValueError, match='no text'):
        serializer.load(b'{"0.50":1}')
    assert calls == [HalfOrPadded.TEXT]


def test_json_custom_key_decoder_runs_once() -> None:
    calls = []

    def decode(value: str) -> str:
        calls.append(value)
        raise ValueError('bad key')

    serializer = Serializer(dict[Annotated[str, CustomEncoder(serialize=str, deserialize=decode)], int], codec=JSON)
    with pytest.raises(ValueError, match='bad key'):
        serializer.load(b'{"k":1}')
    assert calls == ['k']


@pytest.mark.parametrize(
    ('annotation', 'with_none', 'without_none'),
    [(dict[Optional[int], int], {None: 1}, {1: 2}), (dict[Optional[str], int], {None: 1, 'None': 2}, {'a': 2})],
    ids=['int', 'str'],
)
def test_json_refuses_none_keys(annotation: Any, with_none: Any, without_none: Any) -> None:
    serializer = Serializer(annotation, codec=JSON)
    with pytest.raises(SchemaValidationError, match='None dict key'):
        serializer.dump(with_none)
    assert serializer.load(serializer.dump(without_none)) == without_none
