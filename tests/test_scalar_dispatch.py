from dataclasses import dataclass
from typing import Annotated, Any, Optional

import pytest
from multidict import MultiDict
from serpyco_rs import MSGPACK, Codec, ErrorItem, SchemaValidationError, Serializer
from serpyco_rs.metadata import CustomEncoder, Max, Min, MinLength, post_load

from tests._codecs import as_python, dump_any, parametrize_codec, parametrize_codec_or_dict


def _load(t: Any, value: Any, codec: Optional[Codec]) -> Any:
    s = Serializer(t, codec=codec)
    return s.load(value if codec is None else dump_any(codec, value))


def _dump(t: Any, value: Any, codec: Optional[Codec]) -> Any:
    return as_python(codec, Serializer(t, codec=codec).dump(value))


def _errors(t: Any, value: Any, codec: Optional[Codec]) -> list[ErrorItem]:
    with pytest.raises(SchemaValidationError) as exc_info:
        _load(t, value, codec)
    return exc_info.value.errors


@parametrize_codec_or_dict
def test_custom_serialize_only_on_str_field(codec):
    @dataclass
    class A:
        v: Annotated[str, CustomEncoder[str, str](serialize=str.upper)]

    assert _dump(A, A('ab'), codec) == {'v': 'AB'}
    assert _load(A, {'v': 'ab'}, codec) == A('ab')


@parametrize_codec_or_dict
def test_custom_deserialize_only_on_int_field(codec):
    @dataclass
    class A:
        v: Annotated[int, CustomEncoder[int, int](deserialize=lambda v: v * 2)]

    assert _load(A, {'v': 3}, codec) == A(6)
    assert _dump(A, A(3), codec) == {'v': 3}


@parametrize_codec_or_dict
def test_post_load_on_str_and_int_fields(codec):
    @dataclass
    class A:
        s: Annotated[str, post_load(str.upper)]
        i: Annotated[int, post_load(lambda v: v + 1)]

    assert _load(A, {'s': 'ab', 'i': 1}, codec) == A('AB', 2)
    assert _dump(A, A('x', 1), codec) == {'s': 'x', 'i': 1}


@parametrize_codec_or_dict
def test_constrained_str_dict_key_still_validated(codec):
    errors = _errors(dict[Annotated[str, MinLength(2)], int], {'a': 1}, codec)
    assert [e.instance_path for e in errors] == ['a']


@parametrize_codec_or_dict
def test_unbounded_int_beyond_i64_roundtrip(codec):
    if codec is MSGPACK:
        pytest.skip('MessagePack cannot encode ints beyond 64 bits')
    value = [2**70, -(2**70), 0]
    assert _dump(list[int], value, codec) == value
    assert _load(list[int], value, codec) == value


@parametrize_codec_or_dict
def test_bounded_int_and_float_still_enforced(codec):
    assert _errors(list[Annotated[int, Max(5)]], [6], codec)[0].instance_path == '0'
    if codec is not MSGPACK:
        assert _errors(list[Annotated[int, Max(5)]], [2**70], codec) == [
            ErrorItem(message=f'{2**70} is greater than the maximum of 5', instance_path='0')
        ]
    assert _errors(list[Annotated[float, Min(0)]], [-1.5], codec)[0].instance_path == '0'


@parametrize_codec
def test_bool_rejected_on_int_and_float_codec_dump(codec):
    for t in (list[int], list[float]):
        with pytest.raises(SchemaValidationError):
            Serializer(t, codec=codec).dump([True])


@parametrize_codec_or_dict
def test_short_and_nested_lists(codec):
    for t, v in (
        (list[int], []),
        (list[int], [7]),
        (list[list[str]], [[], ['a'], ['b', 'c']]),
    ):
        assert _load(t, v, codec) == v
        assert _dump(t, v, codec) == v
    errors = _errors(list[list[int]], [[1], [2, 'x']], codec)
    assert [e.instance_path for e in errors] == ['1/1']


def test_query_params_unbounded_scalars():
    @dataclass
    class A:
        i: int
        f: float
        b: bool
        s: str

    s = Serializer(A)
    got = s.load_query_params(MultiDict({'i': '1', 'f': '1.5', 'b': 'true', 's': 'x'}))
    assert got == A(1, 1.5, True, 'x')
