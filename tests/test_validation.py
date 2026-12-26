import uuid
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal, TypedDict, Union

import pytest
from serpyco_rs import JSON, SchemaValidationError, Serializer
from serpyco_rs._impl import ErrorItem
from serpyco_rs.metadata import CustomEncoder, Discriminator, Max, MaxLength, Min, MinLength, Pattern, post_load

from tests._codecs import dump_any, parametrize_codec_or_dict


def _check_errors(s: Serializer, value: Any, expected_errors: list[ErrorItem]):
    with pytest.raises(SchemaValidationError) as native_schema_error:
        s.load(value)

    assert native_schema_error.value.errors == expected_errors


@pytest.mark.parametrize(
    ['value', 'err'],
    [
        (1, '1 is less than the minimum of 10'),
        (101, '101 is greater than the maximum of 100'),
    ],
)
def test_integer_validation(value, err):
    s = Serializer(Annotated[int, Min(10), Max(100)])
    _check_errors(s, value, [ErrorItem(message=err, instance_path='')])


def test_integer_validation__inclusive_boundary():
    """Min and Max are inclusive by default."""
    s = Serializer(Annotated[int, Min(10), Max(100)])
    assert s.load(10) == 10
    assert s.load(100) == 100


def test_integer_validation__not_inclusive():
    s = Serializer(Annotated[int, Min(10, inclusive=False), Max(100, inclusive=False)])
    _check_errors(s, 10, [ErrorItem(message='10 is less than the minimum of 10', instance_path='')])
    _check_errors(s, 100, [ErrorItem(message='100 is greater than the maximum of 100', instance_path='')])
    assert s.load(11) == 11
    assert s.load(99) == 99


def test_integer_validation__invalid_type():
    s = Serializer(int)
    _check_errors(s, '1', [ErrorItem(message='"1" is not of type "integer"', instance_path='')])


def test_integer__custom_encoder():
    s = Serializer(Annotated[int, CustomEncoder(serialize=lambda x: x + 1, deserialize=lambda x: x - 1)])
    assert s.dump(10) == 11
    assert s.load(10) == 9


@pytest.mark.parametrize(
    ['value', 'err'],
    [
        ('hello', '"hello" is shorter than 6 characters'),
        ('hello world', '"hello world" is longer than 8 characters'),
    ],
)
def test_string_validation(value, err):
    s = Serializer(Annotated[str, MinLength(6), MaxLength(8)])
    _check_errors(s, value, [ErrorItem(message=err, instance_path='')])


def test_string_validation__inclusive_boundary():
    """MinLength and MaxLength are inclusive."""
    s = Serializer(Annotated[str, MinLength(6), MaxLength(8)])
    assert s.load('abcdef') == 'abcdef'
    assert s.load('abcdefgh') == 'abcdefgh'


def test_string_pattern__match():
    s = Serializer(Annotated[str, Pattern('^[a-z]+$')])
    assert s.load('abc') == 'abc'


def test_string_pattern__mismatch():
    s = Serializer(Annotated[str, Pattern('^[a-z]+$')])
    _check_errors(s, 'abc1', [ErrorItem(message='"abc1" does not match "^[a-z]+$"', instance_path='')])


def test_string_pattern__is_unanchored_search():
    s = Serializer(Annotated[str, Pattern('[0-9]')])
    assert s.load('abc1def') == 'abc1def'


def test_string_pattern__combined_with_length():
    s = Serializer(Annotated[str, MinLength(2), Pattern('^[a-z]+$')])
    _check_errors(s, 'a', [ErrorItem(message='"a" is shorter than 2 characters', instance_path='')])
    _check_errors(s, 'a1', [ErrorItem(message='"a1" does not match "^[a-z]+$"', instance_path='')])


def test_string_pattern__field_path():
    @dataclass
    class Foo:
        name: Annotated[str, Pattern('^[a-z]+$')]

    s = Serializer(Foo)
    _check_errors(s, {'name': 'A'}, [ErrorItem(message='"A" does not match "^[a-z]+$"', instance_path='name')])


def test_string_pattern__dict_key():
    s = Serializer(dict[Annotated[str, Pattern('^[a-z]+$')], int])
    assert s.load({'ab': 1}) == {'ab': 1}
    _check_errors(s, {'A1': 1}, [ErrorItem(message='"A1" does not match "^[a-z]+$"', instance_path='A1')])


@pytest.mark.parametrize('pattern', ['(', r'^[a-z]+\Z'])
def test_string_pattern__invalid_regex(pattern):
    with pytest.raises(ValueError, match='Invalid Pattern'):
        Serializer(Annotated[str, Pattern(pattern)])


def test_string_pattern__dollar_rejects_trailing_newline():
    s = Serializer(Annotated[str, Pattern('^[a-z]+$')])
    _check_errors(s, 'abc\n', [ErrorItem(message='"abc\n" does not match "^[a-z]+$"', instance_path='')])


def test_string_pattern__lookahead():
    s = Serializer(Annotated[str, Pattern(r'^(?=.*\d)[a-z\d]+$')])
    assert s.load('abc1') == 'abc1'
    with pytest.raises(SchemaValidationError):
        s.load('abc')


def test_string_pattern__unicode_property():
    s = Serializer(Annotated[str, Pattern(r'^\p{L}+$')])
    assert s.load('привет') == 'привет'


def test_string_pattern__lone_surrogate():
    s = Serializer(Annotated[str, Pattern('^a')])
    assert s.load('a\ud800') == 'a\ud800'


def test_string_pattern__on_non_str():
    with pytest.raises(RuntimeError, match='Pattern applies only to `str`'):
        Serializer(Annotated[int, Pattern('^1$')])


def test_string_pattern__on_optional_str():
    with pytest.raises(RuntimeError, match='Pattern applies only to `str`'):
        Serializer(Annotated[str | None, Pattern('^a$')])


def test_string_pattern__optional_with_annotated_str():
    s = Serializer(Annotated[str, Pattern('^a$')] | None)
    assert s.load(None) is None
    assert s.load('a') == 'a'


def test_string_validation__invalid_type():
    s = Serializer(str)
    _check_errors(s, 1, [ErrorItem(message='1 is not of type "string"', instance_path='')])


@pytest.mark.parametrize(
    ['value', 'err'],
    [
        (1.1, '1.1 is less than the minimum of 10'),
        (101.2, '101.2 is greater than the maximum of 100'),
        (1, '1 is less than the minimum of 10'),
        (101, '101 is greater than the maximum of 100'),
    ],
)
def test_float_validation(value, err):
    s = Serializer(Annotated[float, Min(10.0), Max(100.0)])

    with pytest.raises(SchemaValidationError) as e:
        s.load(value)

    assert e.value.errors == [ErrorItem(message=err, instance_path='')]


def test_float_validation__inclusive_boundary():
    """Min and Max are inclusive by default for floats."""
    s = Serializer(Annotated[float, Min(10.0), Max(100.0)])
    assert s.load(10.0) == 10.0
    assert s.load(100.0) == 100.0


def test_float_validation__not_inclusive():
    s = Serializer(Annotated[float, Min(10.0, inclusive=False), Max(100.0, inclusive=False)])
    with pytest.raises(SchemaValidationError):
        s.load(10.0)
    with pytest.raises(SchemaValidationError):
        s.load(100.0)
    assert s.load(10.1) == 10.1
    assert s.load(99.9) == 99.9


def test_float_validation__invalid_type():
    s = Serializer(float)
    with pytest.raises(SchemaValidationError) as e:
        s.load('1.1')

    assert e.value.errors == [ErrorItem(message='"1.1" is not of type "number"', instance_path='')]


def test_float_validation__bool_is_not_a_number():
    serializer = Serializer(float)
    with pytest.raises(SchemaValidationError) as e:
        serializer.load(True)
    assert e.value.errors == [ErrorItem(message='True is not of type "number"', instance_path='')]


def test_float_validation__bool_skips_float_union_member():
    negated = Annotated[bool, post_load(lambda b: not b)]
    assert Serializer(Union[float, negated]).load(True) is False
    with pytest.raises(SchemaValidationError):
        Serializer(Union[float, str]).load(True)


@pytest.mark.parametrize(
    ['value', 'err'],
    [
        ('1.1', '1.1 is less than the minimum of 10'),
        ('101.2', '101.2 is greater than the maximum of 100'),
    ],
)
def test_decimal_validation(value, err):
    s = Serializer(Annotated[Decimal, Min(10), Max(100)])

    with pytest.raises(SchemaValidationError) as e:
        s.load(value)

    assert e.value.errors == [ErrorItem(message=err, instance_path='')]


def test_decimal_validation__inclusive_boundary():
    """Min and Max are inclusive by default for Decimal."""
    s = Serializer(Annotated[Decimal, Min(10), Max(100)])
    assert s.load('10') == Decimal('10')
    assert s.load('100') == Decimal('100')


def test_decimal_validation__invalid_type():
    s = Serializer(Decimal)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "decimal"', instance_path='')]


@parametrize_codec_or_dict
def test_decimal_validation__exponent_out_of_range(codec):
    """`Decimal` raises `InvalidOperation` for it, not `ValueError`."""
    value = '1e99999999999999999999'
    data = value if codec is None else dump_any(codec, value)
    with pytest.raises(SchemaValidationError) as e:
        Serializer(Decimal, codec=codec).load(data)
    assert e.value.errors == [ErrorItem(message=f'"{value}" is not of type "decimal"', instance_path='')]
    assert Serializer(Union[Decimal, str], codec=codec).load(data) == value


def test_decimal_validation__json_number_exponent_out_of_range():
    with pytest.raises(SchemaValidationError):
        Serializer(Decimal, codec=JSON).load('1e99999999999999999999')


def test_boolean_validation__invalid_type():
    s = Serializer(bool)
    _check_errors(s, 'foo', [ErrorItem(message='"foo" is not of type "boolean"', instance_path='')])


def test_uuid_validation__invalid_type():
    s = Serializer(uuid.UUID)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "uuid"', instance_path='')]


def test_time_validation__invalid_type():
    s = Serializer(time)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "time"', instance_path='')]


def test_datetime_validation__invalid_type():
    s = Serializer(datetime)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "datetime"', instance_path='')]


def test_date_validation__invalid_type():
    s = Serializer(date)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "date"', instance_path='')]


@pytest.mark.parametrize('value', ['0', '86400', '-86400', '1700006400', '1700006400000'])
def test_date_validation__unix_timestamp(value):
    with pytest.raises(SchemaValidationError) as e:
        Serializer(date).load(value)
    assert e.value.errors == [ErrorItem(message=f'"{value}" is not of type "date"', instance_path='')]

    with pytest.raises(SchemaValidationError):
        Serializer(date, codec=JSON).load(f'"{value}"'.encode())


def test_dataclass_validation__invalid_type():
    @dataclass
    class A:
        a: int

    s = Serializer(A)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "object"', instance_path='')]


def test_dataclass_validation__missing_field():
    @dataclass
    class A:
        a: int

    s = Serializer(A)
    _check_errors(s, {}, [ErrorItem(message='"a" is a required property', instance_path='a')])


def test_dataclass_validation__missing_field__with_instance_path():
    @dataclass
    class Foo:
        a: int

    @dataclass
    class Bar:
        foo: Foo

    s = Serializer(Bar)
    _check_errors(s, {'foo': {}}, [ErrorItem(message='"a" is a required property', instance_path='foo/a')])


def test_typed_dict_validation__invalid_type():
    class A(TypedDict):
        a: int

    s = Serializer(A)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "dict"', instance_path='')]


def _bad_property_instance():
    # A property raising AttributeError from *inside* (attribute exists, user code is
    # broken) — distinct from "wrong shape". __repr__ stays working so only the property fails.
    @dataclass
    class Bar:
        a: int
        b: str = ''

    class BadBar:
        a = 1

        @property
        def b(self) -> str:
            raise AttributeError('internal bug in my property')

        def __repr__(self) -> str:
            return 'BadBar()'

    return Bar, BadBar()


def test_entity_dump__attribute_error_from_property_is_chained():
    # Dump maps a missing attribute to a schema mismatch so an untagged union can skip
    # the member; the original AttributeError must survive as __cause__, not vanish.
    bar_cls, broken = _bad_property_instance()
    s = Serializer(bar_cls)

    with pytest.raises(SchemaValidationError) as e:
        s.dump(broken)

    assert isinstance(e.value.__cause__, AttributeError)
    assert 'internal bug in my property' in str(e.value.__cause__)


def test_typed_dict_validation__invalid_type_nested():
    # A non-dict value for a nested TypedDict must report its instance_path
    # (regression: the load guard used to emit a path-less dump-style error).
    class Inner(TypedDict):
        x: int

    class Outer(TypedDict):
        inner: Inner

    s = Serializer(Outer)
    with pytest.raises(SchemaValidationError) as e:
        s.load({'inner': 'notadict'})

    assert e.value.errors == [ErrorItem(message='"notadict" is not of type "dict"', instance_path='inner')]


def test_typed_dict_validation__missing_field():
    class A(TypedDict):
        a: int

    s = Serializer(A)
    _check_errors(s, {}, [ErrorItem(message='"a" is a required property', instance_path='a')])


def test_typed_dict_validation__missing_field__with_instance_path():
    class Foo(TypedDict):
        a: int

    class Bar(TypedDict):
        foo: Foo

    s = Serializer(Bar)
    _check_errors(s, {'foo': {}}, [ErrorItem(message='"a" is a required property', instance_path='foo/a')])


def test_list_validation__invalid_type():
    s = Serializer(list[int])
    _check_errors(s, 'foo', [ErrorItem(message='"foo" is not of type "list"', instance_path='')])


def test_list_validation__invalid_item_type():
    s = Serializer(list[int])
    _check_errors(s, [2, 3, 'foo'], [ErrorItem(message='"foo" is not of type "integer"', instance_path='2')])


def test_enum_validation__invalid_type():
    class A(Enum):
        A = 1
        B = 'foo'

    s = Serializer(A)
    _check_errors(s, 'bar', [ErrorItem(message='"bar" is not one of [1, "foo"]', instance_path='')])


def test_dict_validation__invalid_type():
    s = Serializer(dict[str, int])
    _check_errors(s, 'foo', [ErrorItem(message='"foo" is not of type "dict"', instance_path='')])


def test_dict_validation__invalid_value_type():
    s = Serializer(dict[str, int])
    _check_errors(s, {'foo': 1, 'bar': '2'}, [ErrorItem(message='"2" is not of type "integer"', instance_path='bar')])


def test_dict_validation__invalid_key_type():
    s = Serializer(dict[str, int])
    with pytest.raises(SchemaValidationError) as e:
        s.load({1: 1})

    assert e.value.errors == [ErrorItem(message='1 is not of type "string"', instance_path='1')]


def test_tuple_validation__invalid_type():
    s = Serializer(tuple[int, str])
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "sequence"', instance_path='')]


def test_tuple_validation__invalid_item_type():
    s = Serializer(tuple[int, str])
    _check_errors(s, [1, 2], [ErrorItem(message='2 is not of type "string"', instance_path='1')])


def test_tuple_validation__invalid_length():
    s = Serializer(tuple[int, str])

    with pytest.raises(SchemaValidationError) as e:
        s.load([1])

    assert e.value.errors == [ErrorItem(message='[1] has less than 2 items', instance_path='')]

    with pytest.raises(SchemaValidationError) as e:
        s.load([1, 'foo', 3])

    assert e.value.errors == [ErrorItem(message="[1, 'foo', 3] has more than 2 items", instance_path='')]


def test_dict_validation__too_few_properties():
    s = Serializer(Annotated[dict[str, int], MinLength(2)])
    _check_errors(s, {'a': 1}, [ErrorItem(message="{'a': 1} has less than 2 properties", instance_path='')])


def test_dict_validation__too_many_properties():
    s = Serializer(Annotated[dict[str, int], MaxLength(1)])
    _check_errors(
        s, {'a': 1, 'b': 2}, [ErrorItem(message="{'a': 1, 'b': 2} has more than 1 properties", instance_path='')]
    )


def test_dict_validation__instance_path():
    @dataclass
    class Holder:
        values: Annotated[dict[str, int], MaxLength(1)]

    s = Serializer(Holder)
    _check_errors(
        s,
        {'values': {'a': 1, 'b': 2}},
        [ErrorItem(message="{'a': 1, 'b': 2} has more than 1 properties", instance_path='values')],
    )


def test_dict_validation__inclusive_boundary():
    s = Serializer(Annotated[dict[str, int], MinLength(1), MaxLength(2)])
    assert s.load({'a': 1}) == {'a': 1}
    assert s.load({'a': 1, 'b': 2}) == {'a': 1, 'b': 2}


def test_bytes_validation__invalid_type():
    s = Serializer(bytes)
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "bytes"', instance_path='')]


@dataclass
class A:
    type: Literal['A']
    a: int


@dataclass
class B:
    type: Literal['B']
    b: str


def test_tagged_union_validation__invalid_type():
    s = Serializer(Annotated[Union[A, B], Discriminator('type')])
    with pytest.raises(SchemaValidationError) as e:
        s.load('foo')

    assert e.value.errors == [ErrorItem(message='"foo" is not of type "dict"', instance_path='')]


def test_tagged_union_validation__invalid_discriminator():
    s = Serializer(Annotated[Union[A, B], Discriminator('type')])
    with pytest.raises(SchemaValidationError) as e:
        s.load({'type': 'C'})

    assert e.value.errors == [
        ErrorItem(message='"C" is not one of ["A", "B"] discriminator values', instance_path='type')
    ]


def test_tagged_union_validation__discriminator_missing():
    s = Serializer(Annotated[Union[A, B], Discriminator('type')])
    with pytest.raises(SchemaValidationError) as e:
        s.load({})

    assert e.value.errors == [ErrorItem(message='"type" is a required property', instance_path='type')]


def test_dump_tagged_union_validation__discriminator_missing():
    s = Serializer(Annotated[Union[A, B], Discriminator('type')])
    with pytest.raises(SchemaValidationError) as e:
        s.dump({})

    assert e.value.errors == [ErrorItem(message='"type" is a required property', instance_path='type')]


def test_literal_validation__invalid_value():
    s = Serializer(Literal['foo', 'bar'])
    with pytest.raises(SchemaValidationError) as e:
        s.load(1)

    assert e.value.errors == [ErrorItem(message='1 is not one of ["foo", "bar"]', instance_path='')]


def test_instance_path():
    @dataclass
    class Foo:
        a: int

    @dataclass
    class Bar:
        foo: tuple[Foo]

    @dataclass
    class Baz:
        bar: list[Bar]

    s = Serializer(Baz)
    _check_errors(
        s,
        {'bar': [{'foo': [{'a': 1}]}, {'foo': [{'b': 1}]}]},
        [ErrorItem(message='"a" is a required property', instance_path='bar/1/foo/0/a')],
    )
