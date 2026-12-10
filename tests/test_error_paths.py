"""Pins the exact (message, instance_path) of schema errors on the dict path and every codec."""

from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Any, Literal, Union

import pytest
from multidict import MultiDict

from serpyco_rs import SchemaValidationError, Serializer
from serpyco_rs.metadata import Discriminator, Flatten, deserialize_with, post_load

from tests._codecs import dump_any, parametrize_codec_or_dict


def load_exc(codec, t, data):
    serializer = Serializer(t) if codec is None else Serializer(t, codec=codec)
    raw = data if codec is None else dump_any(codec, data)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load(raw)
    return exc_info.value


def load_errors(codec, t, data):
    return [(e.message, e.instance_path) for e in load_exc(codec, t, data).errors]


@dataclass
class Item:
    v: int


class Color(str, Enum):
    RED = 'red'


@dataclass
class Inner:
    x: int


@dataclass
class Outer:
    inner: Annotated[Inner, Flatten]


@dataclass
class Cat:
    kind: Literal['cat']


@dataclass
class Dog:
    kind: Literal['dog']


@dataclass
class Owner:
    pet: Annotated[Union[Cat, Dog], Discriminator('kind')]


@dataclass
class A:
    items: list[Item]


@dataclass
class B:
    items: list[str]


INT_ERR = '"x" is not of type "integer"'


@parametrize_codec_or_dict
def test_nested_list_dict_entity(codec):
    assert load_errors(codec, list[dict[str, Item]], [{'a': {'v': 'x'}}]) == [(INT_ERR, '0/a/v')]


@parametrize_codec_or_dict
def test_enum_dict_value(codec):
    assert load_errors(codec, dict[Color, int], {'red': 'x'}) == [(INT_ERR, 'red')]


@parametrize_codec_or_dict
def test_enum_dict_key(codec):
    assert load_errors(codec, dict[Color, int], {'blue': 1}) == [('"blue" is not one of ["red"]', 'blue')]


@parametrize_codec_or_dict
def test_flatten_missing(codec):
    assert load_errors(codec, Outer, {}) == [('"x" is a required property', 'x')]


@parametrize_codec_or_dict
def test_flatten_wrong_type(codec):
    assert load_errors(codec, Outer, {'x': 's'}) == [('"s" is not of type "integer"', 'x')]


@parametrize_codec_or_dict
def test_discriminator_missing(codec):
    assert load_errors(codec, Owner, {'pet': {}}) == [('"kind" is a required property', 'pet/kind')]


@parametrize_codec_or_dict
def test_discriminator_not_a_string(codec):
    expected = [('"123" is not one of ["cat", "dog"] discriminator values', 'pet')]
    assert load_errors(codec, Owner, {'pet': {'kind': 123}}) == expected


@parametrize_codec_or_dict
def test_discriminator_unknown(codec):
    expected = [('"cow" is not one of ["cat", "dog"] discriminator values', 'pet/kind')]
    assert load_errors(codec, Owner, {'pet': {'kind': 'cow'}}) == expected


class WeirdStr(str):
    def __str__(self):
        return 'WEIRD'


# Own members: `Discriminator(WeirdStr('kind')) == Discriminator('kind')`, so reusing
# `Union[Cat, Dog]` would hit `Owner`'s cached description and its plain name.
@dataclass
class WeirdCat:
    kind: Literal['cat']


@dataclass
class WeirdDog:
    kind: Literal['dog']


@dataclass
class WeirdOwner:
    p: Annotated[Union[WeirdCat, WeirdDog], Discriminator(WeirdStr('kind'))]


@parametrize_codec_or_dict
def test_discriminator_str_subclass_unknown(codec):
    expected = [('"bird" is not one of ["cat", "dog"] discriminator values', 'p/kind')]
    assert load_errors(codec, WeirdOwner, {'p': {'kind': 'bird'}}) == expected


# Unlike the unknown tag, the missing tag renders the name through its `__str__` (message and path).
@parametrize_codec_or_dict
def test_discriminator_str_subclass_missing(codec):
    assert load_errors(codec, WeirdOwner, {'p': {}}) == [('"WEIRD" is a required property', 'p/WEIRD')]


@parametrize_codec_or_dict
def test_deserialize_with_callback(codec):
    inner = Serializer(Item)

    def load_item(value):
        return inner.load(value)

    t = list[Annotated[Item, deserialize_with(load_item)]]
    exc = load_exc(codec, t, [{'v': 'x'}])
    assert [(e.message, e.instance_path) for e in exc.errors] == [(INT_ERR, '0/v')]
    assert isinstance(exc.__cause__, SchemaValidationError)
    assert [(e.message, e.instance_path) for e in exc.__cause__.errors] == [(INT_ERR, 'v')]


@parametrize_codec_or_dict
def test_post_load_value_error(codec):
    def fail(value):
        raise ValueError('boom')

    exc = load_exc(codec, list[Annotated[int, post_load(fail)]], [1])
    assert [(e.message, e.instance_path) for e in exc.errors] == [('boom', '0')]
    assert type(exc.__cause__) is ValueError
    assert str(exc.__cause__) == 'boom'


# The union's own message embeds the input rendered by the format (Python repr for dict/msgpack, compact JSON).
UNION_MESSAGE = {
    None: '{\'items\': [1]} is not of type "tests.test_error_paths.A | tests.test_error_paths.B"',
    'json': '{"items":[1]} is not of type "tests.test_error_paths.A | tests.test_error_paths.B"',
    'msgpack': '{\'items\': [1]} is not of type "tests.test_error_paths.A | tests.test_error_paths.B"',
}


@parametrize_codec_or_dict
def test_untagged_union_deep_miss(codec):
    name = None if codec is None else codec._name
    assert load_errors(codec, Union[A, B], {'items': [1]}) == [(UNION_MESSAGE[name], '')]


def test_load_query_params_bad_int():
    @dataclass
    class Query:
        id: int

    with pytest.raises(SchemaValidationError) as exc_info:
        Serializer(Query).load_query_params(MultiDict({'id': 'a'}))
    assert [(e.message, e.instance_path) for e in exc_info.value.errors] == [('"a" is not of type "integer"', 'id')]


def test_path_render_single_index_and_raw_slash_key():
    s = Serializer(list[int])
    with pytest.raises(SchemaValidationError) as exc_info:
        s.load([1, 'x'])
    assert [e.instance_path for e in exc_info.value.errors] == ['1']

    s = Serializer(dict[str, list[int]])
    with pytest.raises(SchemaValidationError) as exc_info:
        s.load({'a/b': [1, 'x']})
    assert [e.instance_path for e in exc_info.value.errors] == ['a/b/1']


@dataclass
class DictHolder:
    d: dict[str, int]


@dataclass
class HolderList:
    xs: list[DictHolder]


def dict_err(codec):
    # The dict path renders the value as a quoted string, the codecs as a bare literal.
    return '"1" is not of type "dict"' if codec is None else '1 is not of type "dict"'


@parametrize_codec_or_dict
def test_nested_non_dict_reports_field_path(codec):
    assert load_errors(codec, DictHolder, {'d': 1}) == [(dict_err(codec), 'd')]


@parametrize_codec_or_dict
def test_nested_non_dict_path_is_fully_attached(codec):
    assert load_errors(codec, HolderList, {'xs': [{'d': 1}]}) == [(dict_err(codec), 'xs/0/d')]
