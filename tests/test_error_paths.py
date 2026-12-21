"""Pins the exact (message, instance_path) of schema errors on the dict path and every codec."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Any, Literal, Optional, TypedDict, Union

import pytest
from multidict import MultiDict

from serpyco_rs import JSON, SchemaValidationError, Serializer
from serpyco_rs.metadata import Alias, Discriminator, Flatten, deserialize_with, post_load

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


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    'value',
    [
        pytest.param([1], id='not-an-object'),
        # Both members fail at `items/0`: nothing tells which one was meant.
        pytest.param({'items': [1]}, id='tie'),
    ],
)
def test_untagged_union_reports_itself_when_no_member_is_closest(codec, value):
    (message, path), *rest = load_errors(codec, Union[A, B], value)
    assert (message.endswith(f'is not of type "{Union[A, B]!r}"'), path, rest) == (True, '', [])


@dataclass
class Lives:
    kind: Literal['cat']
    lives: int


@dataclass
class Good:
    kind: Literal['dog']
    good: bool


@parametrize_codec_or_dict
@pytest.mark.parametrize('tp', [Union[Lives, Good], Union[Good, Lives]], ids=['cat-first', 'dog-first'])
def test_untagged_union_reports_a_real_error_over_a_literal_mismatch(codec, tp):
    # A literal mismatch only says "another member" (#309).
    assert load_errors(codec, tp, {'kind': 'cat', 'lives': 'nine'}) == [('"nine" is not of type "integer"', 'lives')]


@dataclass
class Point:
    x: int
    y: int


@dataclass
class Named:
    id: int
    name: str


@parametrize_codec_or_dict
@pytest.mark.parametrize('tp', [Union[Point, Named], Union[Named, Point]], ids=['point-first', 'named-first'])
def test_untagged_union_reports_a_real_error_over_a_missing_field(codec, tp):
    # Point misses `x`: not its shape, while Named got as far as a wrong type.
    assert load_errors(codec, tp, {'id': 1, 'name': 5}) == [('5 is not of type "string"', 'name')]


@parametrize_codec_or_dict
def test_untagged_union_with_only_missing_fields_reports_itself(codec):
    (message, path), *rest = load_errors(codec, Union[Point, Named], {'id': 1})
    assert (message.endswith(f'is not of type "{Union[Point, Named]!r}"'), path, rest) == (True, '', [])


@dataclass
class Tagged:
    kind: Literal['d']


@dataclass
class HoldsTagged:
    sub: Tagged


@dataclass
class TaggedValue:
    kind: Literal['b']
    value: int


@parametrize_codec_or_dict
def test_untagged_union_reports_a_real_error_over_a_deeper_tag_mismatch(codec):
    # HoldsTagged gets to `sub/kind`, deeper, but only to find it is not this member.
    tp = Union[HoldsTagged, TaggedValue]
    data = {'kind': 'b', 'value': 'wrong', 'sub': {'kind': 'b'}}
    assert load_errors(codec, tp, data) == [('"wrong" is not of type "integer"', 'value')]


@parametrize_codec_or_dict
def test_untagged_union_reports_the_member_that_got_deepest(codec):
    # B fails at `items/1`, deeper than the wrong type of Point's `x`.
    assert load_errors(codec, Union[Point, B], {'x': 'a', 'items': ['x', 2]}) == [
        ('2 is not of type "string"', 'items/1')
    ]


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


# Dump errors carry the path into the dumped value, by attribute name, as load errors do (#335).


@dataclass
class DumpInner:
    n: int


@dataclass
class DumpOuter:
    items: list[str]
    inner: DumpInner
    aliased: Annotated[list[int], Alias('wire')]


class DumpTyped(TypedDict):
    t: list[int]


def dump_errors(codec, t, value):
    serializer = Serializer(t) if codec is None else Serializer(t, codec=codec)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.dump(value)
    return [e.instance_path for e in exc_info.value.errors]


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('t', 'value', 'path'),
    [
        pytest.param(DumpOuter, DumpOuter(('x',), DumpInner(1), [1]), 'items', id='entity-field'),  # type: ignore[arg-type]
        pytest.param(DumpOuter, DumpOuter(['x'], {'n': 1}, [1]), 'inner', id='nested-entity'),  # type: ignore[arg-type]
        pytest.param(DumpOuter, DumpOuter(['x'], DumpInner(1), (1,)), 'aliased', id='aliased-field'),  # type: ignore[arg-type]
        pytest.param(DumpTyped, {'t': (1,)}, 't', id='typed-dict'),
        pytest.param(list[list[int]], [[1], (2,)], '1', id='list-item'),
        pytest.param(dict[str, list[int]], {'k': (1,)}, 'k', id='dict-value'),
        pytest.param(tuple[int, list[int]], (1, (2,)), '1', id='tuple-item'),
        pytest.param(tuple[list[int], ...], ([1], (2,)), '1', id='var-tuple-item'),
        pytest.param(Sequence[list[int]], ([1], (2,)), '1', id='sequence-item'),
        pytest.param(Mapping[str, list[int]], {'k': (1,)}, 'k', id='mapping-value'),
        pytest.param(dict[str, list[DumpInner]], {'k': [DumpInner(1), 'x']}, 'k/1', id='nested'),
        pytest.param(list[dict[str, list[int]]], [{'k': (1,)}], '0/k', id='dict-value-under-list'),
        pytest.param(list[DumpTyped], [{}], '0/t', id='typed-dict-missing-key'),
    ],
)
def test_dump_error_reports_path(codec, t, value, path):
    assert dump_errors(codec, t, value) == [path]


@pytest.mark.parametrize('codec', [JSON], ids=['json'])
def test_dump_error_of_an_unwritable_key_reports_the_key(codec):
    # JSON has no None key; the error is raised writing the key, after the key encoder took it.
    with pytest.raises(SchemaValidationError) as exc_info:
        Serializer(list[dict[Optional[int], int]], codec=codec).dump([{None: 1}])
    assert [e.instance_path for e in exc_info.value.errors] == ['0/None']
