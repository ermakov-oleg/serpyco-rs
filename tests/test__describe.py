from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Generic, Literal, Optional, TypeVar, Union
from unittest import mock
from unittest.mock import ANY
from uuid import UUID

import attr
import pytest
from serpyco_rs._describe import (
    NOT_SET,
    AnyType,
    ArrayType,
    BooleanType,
    DateTimeType,
    DateType,
    DecimalType,
    DictionaryType,
    DiscriminatedUnionType,
    EntityField,
    EntityType,
    EnumType,
    FloatType,
    IntegerType,
    LiteralType,
    OptionalType,
    StringType,
    TimeType,
    TupleType,
    TypedDictType,
    UnionType,
    UUIDType,
    describe_type,
)
from serpyco_rs.metadata import Alias, CamelCase, Discriminator, Max, MaxLength, Min, MinLength, NoFormat
from typing_extensions import NotRequired, Required, TypedDict


T = TypeVar('T')
U = TypeVar('U')


def test_describe__dataclass__supported():
    class SomeEnum(Enum):
        a = 'a'

    @dataclass
    class SomeOtherEntity:
        a: int

    @dataclass
    class SomeEntity:
        """Doc"""

        a: int
        b: float
        c: Decimal
        d: bool
        e: str
        f: UUID
        g: time
        h: date
        i: datetime
        j: SomeEnum
        k: SomeOtherEntity
        l: list[int]
        m: Sequence[int]
        n: dict[str, int]
        o: Mapping[str, int]
        p: Any

    assert describe_type(SomeEntity) == EntityType(
        cls=SomeEntity,
        name=ANY,
        fields=[
            EntityField(
                name='a',
                field_type=IntegerType(min=None, max=None, custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='a',
            ),
            EntityField(
                name='b',
                field_type=FloatType(min=None, max=None, custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='b',
            ),
            EntityField(
                name='c',
                field_type=DecimalType(min=None, max=None, custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='c',
            ),
            EntityField(
                name='d',
                field_type=BooleanType(custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='d',
            ),
            EntityField(
                name='e',
                field_type=StringType(min_length=None, max_length=None, custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='e',
            ),
            EntityField(
                name='f',
                field_type=UUIDType(custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='f',
            ),
            EntityField(
                name='g',
                field_type=TimeType(custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='g',
            ),
            EntityField(
                name='h',
                field_type=DateType(custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='h',
            ),
            EntityField(
                name='i',
                field_type=DateTimeType(custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='i',
            ),
            EntityField(
                name='j',
                field_type=EnumType(cls=SomeEnum, items=[i for i in SomeEnum], custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='j',
            ),
            EntityField(
                name='k',
                field_type=EntityType(
                    cls=SomeOtherEntity,
                    name=ANY,
                    fields=[
                        EntityField(
                            name='a',
                            field_type=IntegerType(min=None, max=None, custom_encoder=None),
                            doc=None,
                            default=NOT_SET,
                            default_factory=NOT_SET,
                            dict_key='a',
                        )
                    ],
                    doc=None,
                    custom_encoder=None,
                ),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='k',
            ),
            EntityField(
                name='l',
                field_type=ArrayType(
                    item_type=IntegerType(min=None, max=None, custom_encoder=None),
                    ref_name='',
                    custom_encoder=None,
                ),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='l',
            ),
            EntityField(
                name='m',
                field_type=ArrayType(
                    item_type=IntegerType(min=None, max=None, custom_encoder=None),
                    ref_name='',
                    dump_any_sequence=True,
                    custom_encoder=None,
                ),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='m',
            ),
            EntityField(
                name='n',
                field_type=DictionaryType(
                    key_type=StringType(min_length=None, max_length=None, custom_encoder=None),
                    value_type=IntegerType(min=None, max=None, custom_encoder=None),
                    custom_encoder=None,
                ),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='n',
            ),
            EntityField(
                name='o',
                field_type=DictionaryType(
                    key_type=StringType(min_length=None, max_length=None, custom_encoder=None),
                    value_type=IntegerType(min=None, max=None, custom_encoder=None),
                    dump_any_mapping=True,
                    custom_encoder=None,
                ),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='o',
            ),
            EntityField(
                name='p',
                field_type=AnyType(custom_encoder=None),
                doc=None,
                default=NOT_SET,
                default_factory=NOT_SET,
                dict_key='p',
            ),
        ],
        doc='Doc',
        custom_encoder=None,
    )


def test_describe_dataclass__dict_type__works_without_type_parameters():
    @dataclass
    class SomeEntity:
        x: dict

    assert describe_type(SomeEntity).fields[0].field_type == DictionaryType(
        key_type=AnyType(custom_encoder=None),
        value_type=AnyType(custom_encoder=None),
        custom_encoder=None,
    )


def test_describe_dataclass__list_type__works_without_type_parameters():
    @dataclass
    class SomeEntity:
        x: list

    assert describe_type(SomeEntity).fields[0].field_type == ArrayType(
        item_type=AnyType(custom_encoder=None),
        ref_name='',
        custom_encoder=None,
    )


def test_describe_dataclass__field_has_docstring__doc_filled():
    @dataclass
    class SomeEntity:
        x: int
        """Foo"""

    assert describe_type(SomeEntity).fields[0].doc == 'Foo'


def test_describe_dataclass__has_default__default_filled():
    @dataclass
    class SomeEntity:
        x: int = 1

    assert describe_type(SomeEntity).fields[0].default == 1


def test_describe_dataclass__has_default_factory__default_factory_filled():
    def factory():
        return 1

    @dataclass
    class SomeEntity:
        x: int = field(default_factory=factory)

    assert describe_type(SomeEntity).fields[0].default is NOT_SET
    assert describe_type(SomeEntity).fields[0].default_factory == factory


def test_describe_dataclass__generic_but_without_type_vars__filled_by_any():
    @dataclass
    class SomeEntity(Generic[T]):
        x: list[T]

    result: EntityType = describe_type(SomeEntity)
    assert result.fields[0].field_type == ArrayType(
        item_type=AnyType(custom_encoder=None),
        ref_name='',
        custom_encoder=None,
    )


def test_describe_dataclass__generic_with_type_params__expected_right_type():
    @dataclass
    class SomeOtherEntity(Generic[T]):
        x: T

    @dataclass
    class SomeEntity(Generic[T]):
        x: list[T]
        y: SomeOtherEntity[T]

    result: EntityType = describe_type(SomeEntity[int])
    assert result.fields[0].field_type == ArrayType(
        item_type=IntegerType(custom_encoder=None),
        ref_name='',
        custom_encoder=None,
    )
    assert result.fields[1].field_type == EntityType(
        cls=SomeOtherEntity,
        name=ANY,
        fields=[EntityField(name='x', field_type=IntegerType(custom_encoder=None), dict_key='x')],
        custom_encoder=None,
    )


def test_describe_dataclass__used_unknown_type_var__fail():
    @dataclass
    class SomeEntity(Generic[T]):
        x: list[T]
        y: U

    with pytest.raises(RuntimeError) as exc_info:
        describe_type(SomeEntity[int])

    assert exc_info.match('Unfilled TypeVar: ~U')


def test_describe__dataclass_with_forward_ref_annotation__parsed():
    @dataclass
    class SomeEntity:
        x: 'int'

    assert describe_type(SomeEntity).fields[0].field_type == IntegerType(custom_encoder=None)


def test_describe__dataclass_with_invalid_forward_ref_annotation__parsed():
    @dataclass
    class SomeEntity:
        x: 'intt'

    with pytest.raises(NameError) as exc_info:
        describe_type(SomeEntity)

    assert exc_info.match(r'intt')


def test_describe__dataclass_and_annotated_with_min_max__parsed():
    @dataclass
    class SomeEntity:
        x: Annotated[int, Min(10), Max(20)]

    result = describe_type(SomeEntity)

    assert result == EntityType(
        cls=SomeEntity,
        name=ANY,
        fields=[
            EntityField(
                name='x',
                dict_key='x',
                field_type=IntegerType(min=10, max=20, custom_encoder=None),
            )
        ],
        custom_encoder=None,
    )


def test_describe__dataclass_and_annotated_with_min_max_length__parsed():
    @dataclass
    class SomeEntity:
        x: Annotated[str, MinLength(10), MaxLength(20)]

    result = describe_type(SomeEntity)

    assert result == EntityType(
        cls=SomeEntity,
        name=ANY,
        doc=ANY,
        fields=[
            EntityField(
                name='x',
                dict_key='x',
                field_type=StringType(min_length=10, max_length=20, custom_encoder=None),
            )
        ],
        custom_encoder=None,
    )


def test_describe__attrs_and_field_has_docstring__doc_filled():
    @attr.s(auto_attribs=True)
    class SomeEntity:
        x: int
        """Foo"""

    assert describe_type(SomeEntity).fields[0].doc == 'Foo'


def test_describe__attrs_and_has_default__default_filled():
    @attr.s(auto_attribs=True)
    class SomeEntity:
        x: int = 1

    assert describe_type(SomeEntity).fields[0].default == 1


def test_describe__attrs_and_has_default_factory__default_factory_filled():
    def factory():
        return 1

    @attr.s(auto_attribs=True)
    class SomeEntity:
        x: int = attr.ib(default=attr.Factory(factory))
        y: int = attr.ib(factory=factory)

    assert describe_type(SomeEntity).fields[0].default == NOT_SET
    assert describe_type(SomeEntity).fields[0].default_factory == factory
    assert describe_type(SomeEntity).fields[1].default == NOT_SET
    assert describe_type(SomeEntity).fields[1].default_factory == factory


def test_describe__attrs_with_forward_ref_annotation__parsed():
    @attr.s(auto_attribs=True)
    class SomeEntity:
        x: 'int'

    assert describe_type(SomeEntity).fields[0].field_type == IntegerType(custom_encoder=None)


def test_describe__attrs_with_invalid_forward_ref_annotation__parsed():
    @attr.s(auto_attribs=True)
    class SomeEntity:
        x: 'intt'

    with pytest.raises(NameError) as exc_info:
        describe_type(SomeEntity)

    assert exc_info.match('intt')


def test_describe__attrs_and_annotated_with_min_max__parsed():
    @attr.define
    class SomeEntity:
        x: Annotated[int, Min(10), Max(20)]

    result = describe_type(SomeEntity)

    assert result == EntityType(
        cls=SomeEntity,
        name=ANY,
        fields=[
            EntityField(
                name='x',
                dict_key='x',
                field_type=IntegerType(min=10, max=20, custom_encoder=None),
            )
        ],
        custom_encoder=None,
    )


def test_describe__attrs_and_annotated_with_min_max_length__parsed():
    @dataclass
    class SomeEntity:
        x: Annotated[str, MinLength(10), MaxLength(20)]

    result = describe_type(SomeEntity)

    assert result == EntityType(
        cls=SomeEntity,
        name=ANY,
        custom_encoder=None,
        fields=[
            EntityField(
                name='x',
                dict_key='x',
                field_type=StringType(min_length=10, max_length=20, custom_encoder=None),
            )
        ],
    )


def test_describe__type_with_typevar__fail():
    with pytest.raises(RuntimeError) as exc_info:
        describe_type(list[T])

    assert exc_info.match('Unfilled TypeVar: ~T')


def test_describe__unknown_type__fail():
    with pytest.raises(RuntimeError) as exc_info:
        describe_type(set[int])

    assert exc_info.match(r'Unknown type set\[int\]')


def test_describe__optional__wrapped():
    assert describe_type(Optional[int]) == OptionalType(inner=IntegerType(custom_encoder=None), custom_encoder=None)


def test_describe__unions():
    assert describe_type(Union[int, str]) == UnionType(
        item_types=[IntegerType(custom_encoder=None), StringType(custom_encoder=None)],
        ref_name='Union[int, str]',
        custom_encoder=None,
    )


def test_describe__new_style_union_type__wrapped():
    assert describe_type(int | None) == OptionalType(inner=IntegerType(custom_encoder=None), custom_encoder=None)


def test_describe__tuple__parsed():
    assert describe_type(tuple[int, str]) == TupleType(
        item_types=[IntegerType(custom_encoder=None), StringType(custom_encoder=None)],
        ref_name='tuple[int, str]',
        custom_encoder=None,
    )


def test_describe__invalid_tuple__error():
    with pytest.raises(RuntimeError) as exc_info:
        describe_type(tuple)

    assert exc_info.match('Variable length tuples are not supported')


def test_describe__homogeneous_tuple__array():
    assert describe_type(tuple[int, ...]) == ArrayType(
        item_type=IntegerType(custom_encoder=None),
        ref_name='tuple[int, ...]',
        dump_any_sequence=True,
        load_as_tuple=True,
        custom_encoder=None,
    )


def test_describe__dataclass_field_format__parsed():
    @dataclass
    class InnerEntity:
        foo_field: str
        bar_field: int

    @dataclass
    class Entity:
        inner_entity: Annotated[list[InnerEntity], NoFormat]
        some_filed: str

    assert describe_type(Annotated[Entity, CamelCase]) == EntityType(
        cls=Entity,
        name=ANY,
        custom_encoder=None,
        fields=[
            EntityField(
                name='inner_entity',
                dict_key='innerEntity',
                field_type=ArrayType(
                    custom_encoder=None,
                    ref_name='',
                    item_type=EntityType(
                        name=ANY,
                        cls=InnerEntity,
                        fields=[
                            EntityField(
                                name='foo_field',
                                dict_key='foo_field',
                                field_type=StringType(custom_encoder=None),
                            ),
                            EntityField(
                                name='bar_field',
                                dict_key='bar_field',
                                field_type=IntegerType(custom_encoder=None),
                            ),
                        ],
                        doc=mock.ANY,
                        custom_encoder=None,
                    ),
                ),
            ),
            EntityField(
                name='some_filed',
                dict_key='someFiled',
                field_type=StringType(custom_encoder=None),
            ),
        ],
        doc=mock.ANY,
    )


def test_describe__literal():
    assert describe_type(Literal['foo', 'bar']) == LiteralType(args=['foo', 'bar'], custom_encoder=None)


def test_describe__tagged_union():
    @dataclass
    class Foo:
        val: int
        filed_type: Literal['foo']

    @dataclass
    class Bar:
        val: str
        filed_type: Literal['bar']

    @dataclass
    class Base:
        field: Annotated[Union[Foo, Bar], Discriminator('filed_type'), CamelCase]

    assert describe_type(Base) == EntityType(
        cls=Base,
        name=ANY,
        fields=[
            EntityField(
                name='field',
                dict_key='field',
                field_type=DiscriminatedUnionType(
                    item_types={
                        'foo': EntityType(
                            cls=Foo,
                            name=ANY,
                            fields=[
                                EntityField(
                                    name='val',
                                    dict_key='val',
                                    field_type=IntegerType(min=None, max=None, custom_encoder=None),
                                ),
                                EntityField(
                                    name='filed_type',
                                    dict_key='filedType',
                                    field_type=LiteralType(args=['foo'], custom_encoder=None),
                                    is_discriminator_field=True,
                                ),
                            ],
                            doc=mock.ANY,
                            custom_encoder=None,
                        ),
                        'bar': EntityType(
                            cls=Bar,
                            name=ANY,
                            fields=[
                                EntityField(
                                    name='val',
                                    dict_key='val',
                                    field_type=StringType(min_length=None, max_length=None, custom_encoder=None),
                                ),
                                EntityField(
                                    name='filed_type',
                                    dict_key='filedType',
                                    field_type=LiteralType(args=['bar'], custom_encoder=None),
                                    is_discriminator_field=True,
                                ),
                            ],
                            doc=mock.ANY,
                            custom_encoder=None,
                        ),
                    },
                    load_discriminator='filedType',
                    dump_discriminator='filed_type',
                    ref_name='',
                    custom_encoder=None,
                ),
            )
        ],
        doc=mock.ANY,
        custom_encoder=None,
    )


def test_describe__typed_dict():
    class Entity(TypedDict, Generic[T]):
        foo_filed: int
        bar_field: Annotated[NotRequired[str], Alias('barField')]
        generic_field: T

    assert describe_type(Entity[bool]) == TypedDictType(
        name=ANY,
        fields=[
            EntityField(
                name='foo_filed',
                dict_key='foo_filed',
                field_type=IntegerType(custom_encoder=None),
            ),
            EntityField(
                name='bar_field',
                dict_key='barField',
                required=False,
                field_type=StringType(custom_encoder=None),
                default=None,
            ),
            EntityField(
                name='generic_field',
                dict_key='generic_field',
                field_type=BooleanType(custom_encoder=None),
            ),
        ],
        custom_encoder=None,
    )


def test_describe__typed_dict__total_false():
    class Entity(TypedDict, total=False):
        foo: int
        bar: Required[str]

    assert describe_type(Entity) == TypedDictType(
        name=ANY,
        fields=[
            EntityField(
                name='foo',
                dict_key='foo',
                required=False,
                field_type=IntegerType(custom_encoder=None),
                default=None,
            ),
            EntityField(
                name='bar',
                dict_key='bar',
                field_type=StringType(custom_encoder=None),
            ),
        ],
        custom_encoder=None,
    )


def test_describe__dataclass__partial_typevars():
    @dataclass
    class Foo(Generic[T, U]):
        arr: list[T]
        key: U

    @dataclass
    class Bar(Foo[str, U]):
        pass

    assert describe_type(Bar) == EntityType(
        cls=Bar,
        name=ANY,
        fields=[
            EntityField(
                name='arr',
                dict_key='arr',
                field_type=ArrayType(
                    item_type=StringType(custom_encoder=None),
                    ref_name='',
                    custom_encoder=None,
                ),
            ),
            EntityField(name='key', dict_key='key', field_type=AnyType(custom_encoder=None)),
        ],
        custom_encoder=None,
    )
    assert describe_type(Bar[bool]) == EntityType(
        cls=Bar,
        name=ANY,
        fields=[
            EntityField(
                name='arr',
                dict_key='arr',
                field_type=ArrayType(
                    item_type=StringType(custom_encoder=None),
                    ref_name='',
                    custom_encoder=None,
                ),
            ),
            EntityField(name='key', dict_key='key', field_type=BooleanType(custom_encoder=None)),
        ],
        custom_encoder=None,
    )


def test_describe__dataclass__multiple_generic_inheritance():
    @dataclass
    class Foo(Generic[T, U]):
        arr: list[T]
        key: U

    @dataclass
    class Bar(Generic[T]):
        beer: T

    @dataclass
    class Baz(Foo[T, U], Bar[T], Generic[T, U]):
        pass

    @dataclass
    class Baz2(Foo[T, U], Bar[T]):
        pass

    assert describe_type(Baz[int, bool]) == EntityType(
        cls=Baz,
        name=ANY,
        fields=[
            EntityField(name='beer', dict_key='beer', field_type=IntegerType(custom_encoder=None)),
            EntityField(
                name='arr',
                dict_key='arr',
                field_type=ArrayType(
                    item_type=IntegerType(custom_encoder=None),
                    ref_name='',
                    custom_encoder=None,
                ),
            ),
            EntityField(name='key', dict_key='key', field_type=BooleanType(custom_encoder=None)),
        ],
        custom_encoder=None,
    )
    assert describe_type(Baz2[int, bool]) == EntityType(
        cls=Baz2,
        name=ANY,
        fields=[
            EntityField(name='beer', dict_key='beer', field_type=IntegerType(custom_encoder=None)),
            EntityField(
                name='arr',
                dict_key='arr',
                field_type=ArrayType(
                    item_type=IntegerType(custom_encoder=None),
                    ref_name='',
                    custom_encoder=None,
                ),
            ),
            EntityField(name='key', dict_key='key', field_type=BooleanType(custom_encoder=None)),
        ],
        custom_encoder=None,
    )


@pytest.mark.parametrize(
    'make',
    [lambda: Union[int, str], lambda: int | str, lambda: list[int], lambda: tuple[int, str]],
    ids=['union', 'pipe-union', 'list', 'tuple'],
)
def test_describe_type_names_a_type_written_again_the_same(make):
    # Such a type may be a new, equal object each time it is written.
    first = describe_type(make()).ref_name
    assert [describe_type(make()).ref_name for _ in range(3)] == [first] * 3


def test_describe_type_names_classes_of_one_name_apart():
    def item() -> type:
        @dataclass
        class Item:
            v: int

        return Item

    first, second = item(), item()
    first_name = describe_type(first).name
    assert [describe_type(second).name for _ in range(3)] == [f'{first_name}1'] * 3
    assert describe_type(first).name == first_name
