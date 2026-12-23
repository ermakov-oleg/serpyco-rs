import sys
from dataclasses import dataclass
from enum import Enum
from typing import Annotated, ClassVar, Generic, Literal, Optional, TypeVar, Union

import attr
import pytest
from serpyco_rs import SchemaValidationError, Serializer
from serpyco_rs.metadata import Discriminator

T = TypeVar('T')


@dataclass
class Foo:
    val: int
    type: Literal['foo'] = 'foo'


@dataclass
class Bar:
    type: Literal['bar']
    val: str


@dataclass
class Buz:
    type: int
    val: str


@dataclass
class Buzz:
    val: str


@dataclass
class Base:
    childs: list[Annotated[Union[Foo, Bar], Discriminator('type')]]


def test_tagged_union():
    serializer = Serializer(Base)
    val = Base(
        childs=[
            Foo(val=1),
            Bar(type='bar', val='12'),
        ]
    )
    raw = {'childs': [{'type': 'foo', 'val': 1}, {'type': 'bar', 'val': '12'}]}
    assert serializer.dump(val) == raw
    assert serializer.load(raw) == val


def test_tagged_union__invalid_discriminator_type():
    @dataclass
    class Inner:
        field: Annotated[Union[Foo, Bar, Buz], Discriminator('type')]

    with pytest.raises(RuntimeError) as exc_info:
        Serializer(Inner)

    assert exc_info.type is RuntimeError
    assert exc_info.value.args[0] == (
        'Type <class \'tests.test_union.Buz\'> has invalid discriminator field "type" with type "<class \'int\'>". '
        'Discriminator supports Literal[<str>], Literal[Enum] with str values.'
    )


def test_tagged_union__union_arg_has_no_discriminator_field():
    @dataclass
    class Inner:
        field: Annotated[Union[Foo, Bar, Buzz], Discriminator('type')]

    with pytest.raises(RuntimeError) as exc_info:
        Serializer(Inner)

    assert exc_info.type is RuntimeError
    assert exc_info.value.args[0] == 'Type <class \'tests.test_union.Buzz\'> does not have discriminator field "type"'


def test_tagged_union__unsupported_types():
    @dataclass
    class Inner:
        field: Annotated[Union[int, str], Discriminator('type')]

    with pytest.raises(RuntimeError) as exc_info:
        Serializer(Inner)

    assert exc_info.type is RuntimeError
    assert 'Unions supported only for dataclasses or attrs.' in exc_info.value.args[0]


class Kind(Enum):
    B = 'b'


# String annotations, as `from __future__ import annotations` leaves them.
@dataclass
class StrAnnotatedFoo:
    val: 'int'
    cache: 'ClassVar[OnlyForTypeCheckers]'  # noqa: F821
    type: "Literal['a']" = 'a'


@attr.define
class StrAnnotatedBar:
    type: 'Literal[Kind.B]'
    child: 'StrAnnotatedUnion'


@attr.s
class StrAnnotatedBuz:
    type = attr.ib(type="Literal['c']")


StrAnnotatedUnion = Annotated[Union[StrAnnotatedFoo, StrAnnotatedBar, StrAnnotatedBuz], Discriminator('type')]


@pytest.mark.parametrize(
    ['value', 'raw'],
    [
        (
            StrAnnotatedBar(type=Kind.B, child=StrAnnotatedFoo(val=1)),
            {'type': 'b', 'child': {'type': 'a', 'val': 1}},
        ),
        (StrAnnotatedBuz(type='c'), {'type': 'c'}),
    ],
)
def test_tagged_union__string_annotations(value, raw):
    serializer = Serializer(StrAnnotatedUnion)

    assert serializer.dump(value) == raw
    assert serializer.load(raw) == value


def test_tagged_union__duplicate_literal_value():
    @dataclass
    class First:
        type: Literal['x']
        a: int

    @dataclass
    class Second:
        type: Literal['x']
        b: int

    with pytest.raises(RuntimeError) as exc_info:
        Serializer(Annotated[Union[First, Second], Discriminator('type')])

    assert exc_info.value.args[0] == (
        f'Types {First} and {Second} have the same discriminator value "x" for field "type"'
    )


def test_tagged_union__duplicate_enum_and_str_value():
    class Kind(str, Enum):
        X = 'x'

    @dataclass
    class First:
        type: Literal[Kind.X]
        a: int

    @dataclass
    class Second:
        type: Literal['x']
        b: int

    with pytest.raises(RuntimeError, match='same discriminator value "x"'):
        Serializer(Annotated[Union[First, Second], Discriminator('type')])


def test_tagged_union__duplicate_value_in_generic_parametrizations():
    @dataclass
    class Box(Generic[T]):
        type: Literal['box']
        value: T

    with pytest.raises(RuntimeError) as exc_info:
        Serializer(Annotated[Union[Box[int], Box[str]], Discriminator('type')])

    assert 'Box[int]' in exc_info.value.args[0]
    assert 'Box[str]' in exc_info.value.args[0]


@dataclass
class A:
    type: Literal['A']
    params: int
    children: Optional[list['ComponentsT']] = None


@dataclass
class B:
    type: Literal['B']
    params: str
    children: Optional[list['ComponentsT']] = None


ComponentsT = Annotated[Union[A, B], Discriminator('type')]


@pytest.mark.skipif(sys.version_info < (3, 11), reason='requires python3.11 or higher')
def test_tagged_union__with_forward_refs():
    serializer = Serializer(ComponentsT, omit_none=True)
    data: ComponentsT = A(
        type='A',
        params=123,
        children=[
            A(
                type='A',
                params=1234,
            ),
            B(
                type='B',
                params='foo',
                children=[
                    B(
                        type='B',
                        params='bar',
                    )
                ],
            ),
        ],
    )
    raw_data = {
        'type': 'A',
        'params': 123,
        'children': [
            {'params': 1234, 'type': 'A'},
            {'children': [{'params': 'bar', 'type': 'B'}], 'params': 'foo', 'type': 'B'},
        ],
    }
    assert serializer.dump(data) == raw_data
    assert serializer.load(raw_data) == data


def test_tagged_union__camel_case_filed_format():
    @dataclass
    class A:
        discriminator_with_multiple_words: Literal['A']
        a: int

    @dataclass
    class B:
        discriminator_with_multiple_words: Literal['B']
        b: str

    raw_obj = [
        {
            'discriminatorWithMultipleWords': 'A',
            'a': 128,
        },
        {
            'discriminatorWithMultipleWords': 'B',
            'b': 'foo',
        },
    ]
    obj = [
        A(
            discriminator_with_multiple_words='A',
            a=128,
        ),
        B(
            discriminator_with_multiple_words='B',
            b='foo',
        ),
    ]

    serializer = Serializer(
        list[Annotated[Union[A, B], Discriminator('discriminator_with_multiple_words')]],
        camelcase_fields=True,
    )

    assert serializer.dump(obj) == raw_obj
    assert serializer.load(raw_obj) == obj


def test_tagged_union__enum_tag():
    class Type(Enum):
        A = 'A'
        B = 'B'

    @dataclass
    class A:
        type: Literal[Type.A]
        a: int

    @dataclass
    class B:
        type: Literal[Type.B]
        b: str

    raw_obj = [
        {
            'type': 'A',
            'a': 128,
        },
        {
            'type': 'B',
            'b': 'foo',
        },
    ]
    obj = [
        A(
            type=Type.A,
            a=128,
        ),
        B(
            type=Type.B,
            b='foo',
        ),
    ]

    serializer = Serializer(
        list[Annotated[Union[A, B], Discriminator('type')]],
        camelcase_fields=True,
    )

    assert serializer.dump(obj) == raw_obj
    assert serializer.load(raw_obj) == obj


def test_union_simple_types():
    serializer = Serializer(Union[int, str])
    assert serializer.dump(123) == 123
    assert serializer.load(123) == 123
    assert serializer.dump('123') == '123'
    assert serializer.load('123') == '123'


def test_load_union():
    @dataclass
    class Foo:
        val: int

    @dataclass
    class Bar:
        val: str

    serializer = Serializer(Union[Foo, Bar])

    assert serializer.load({'val': 123}) == Foo(val=123)
    assert serializer.load({'val': '123'}) == Bar(val='123')


def test_load_optional_union():
    @dataclass
    class Foo:
        val: int

    serializer = Serializer(Union[Foo, list[Foo], None])

    assert serializer.load({'val': 123}) == Foo(val=123)
    assert serializer.load([{'val': 1}, {'val': 2}]) == [Foo(val=1), Foo(val=2)]
    assert serializer.load(None) is None


def test_load_union_simple_types__invalid_type():
    serializer = Serializer(Union[int, str])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load(123.0)

    assert len(exc_info.value.errors) == 1
    assert exc_info.value.errors[0].instance_path == ''
    assert '123.0 is not of type' in exc_info.value.errors[0].message
