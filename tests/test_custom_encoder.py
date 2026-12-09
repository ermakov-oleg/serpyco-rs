from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

import pytest
from serpyco_rs import ErrorItem, SchemaValidationError, Serializer, ValidationError
from serpyco_rs.metadata import CustomEncoder, deserialize_with, serialize_with


@dataclass
class Foo:
    val: Annotated[str, CustomEncoder[str, str](serialize=str.upper, deserialize=str.lower)]


def test_custom_encoder():
    serializer = Serializer(Foo)
    val = Foo(val='foo')
    raw = {'val': 'FOO'}
    assert serializer.dump(val) == raw
    assert serializer.load(raw) == val


def test_serialize_with():
    serializer = Serializer(Annotated[datetime, serialize_with(lambda x: x)])
    val = datetime.now()
    assert serializer.dump(val) is val


def test_deserialize_with():
    serializer = Serializer(Annotated[datetime, deserialize_with(lambda x: x)])
    val = datetime.now()
    assert serializer.load(val) is val


def test_deserialize_with__validation_error():
    serializer = Serializer(Annotated[int, deserialize_with(int)])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load('foo')

    assert exc_info.value.errors == [
        ErrorItem(message="invalid literal for int() with base 10: 'foo'", instance_path='')
    ]


def test_deserialize_with__non_value_error_keeps_type_prefix():
    def fail(value):
        raise TypeError('bad type')

    serializer = Serializer(Annotated[int, deserialize_with(fail)])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load(1)

    assert exc_info.value.errors == [ErrorItem(message='TypeError: bad type', instance_path='')]


def test_deserialize_with__empty_value_error_gives_type_name():
    class EmptyError(ValueError):
        pass

    def fail(value):
        raise EmptyError()

    serializer = Serializer(Annotated[int, deserialize_with(fail)])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load(1)

    assert exc_info.value.errors == [ErrorItem(message=EmptyError.__qualname__, instance_path='')]


def _raise_validation_error(value):
    raise ValidationError('bad value')


def test_deserialize_with__raises_validation_error():
    @dataclass
    class Data:
        val: Annotated[int, deserialize_with(_raise_validation_error)]

    serializer = Serializer(Data)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load({'val': 1})

    assert exc_info.value.errors == [ErrorItem(message='bad value', instance_path='val')]
    assert isinstance(exc_info.value.__cause__, ValidationError)


def test_deserialize_with__raises_validation_error_subclass():
    class MyError(ValidationError):
        pass

    def fail(value):
        raise MyError('custom')

    serializer = Serializer(Annotated[int, deserialize_with(fail)])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load(1)

    assert exc_info.value.errors == [ErrorItem(message='custom', instance_path='')]
    assert isinstance(exc_info.value.__cause__, MyError)


def test_serialize_with__raises_validation_error():
    serializer = Serializer(Annotated[int, serialize_with(_raise_validation_error)])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.dump(1)

    assert exc_info.value.errors == [ErrorItem(message='bad value', instance_path='')]
    assert isinstance(exc_info.value.__cause__, ValidationError)


def test_deserialize_with__nested_schema_validation_error():
    @dataclass
    class Inner:
        items: list[int]

    inner_serializer = Serializer(Inner)

    @dataclass
    class Outer:
        inner: Annotated[Inner, deserialize_with(inner_serializer.load)]

    serializer = Serializer(Outer)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load({'inner': {'items': [1, 'x']}})

    assert exc_info.value.errors == [ErrorItem(message='"x" is not of type "integer"', instance_path='inner/items/1')]
    assert isinstance(exc_info.value.__cause__, SchemaValidationError)


def test_deserialize_with__nested_schema_validation_error_keeps_all_items():
    def fail(value):
        raise SchemaValidationError(
            'failed', [ErrorItem(message='first', instance_path='a'), ErrorItem(message='second', instance_path='')]
        )

    @dataclass
    class Data:
        val: Annotated[int, deserialize_with(fail)]

    serializer = Serializer(Data)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load({'val': 1})

    assert exc_info.value.errors == [
        ErrorItem(message='first', instance_path='val/a'),
        ErrorItem(message='second', instance_path='val'),
    ]


def test_deserialize_with__nested_schema_validation_error_at_root():
    @dataclass
    class Inner:
        items: list[int]

    serializer = Serializer(Annotated[Inner, deserialize_with(Serializer(Inner).load)])
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load({'items': [1, 'x']})

    assert exc_info.value.errors == [ErrorItem(message='"x" is not of type "integer"', instance_path='items/1')]


def test_deserialize_with__empty_schema_validation_error():
    def fail(value):
        raise SchemaValidationError('failed', [])

    @dataclass
    class Data:
        val: Annotated[int, deserialize_with(fail)]

    serializer = Serializer(Data)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load({'val': 1})

    assert exc_info.value.errors == [ErrorItem(message='failed', instance_path='val')]


def test_deserialize_with__schema_validation_error_in_union_tries_next_member():
    @dataclass
    class Inner:
        items: list[int]

    serializer = Serializer(Annotated[Inner, deserialize_with(Serializer(Inner).load)] | str)
    assert serializer.load('foo') == 'foo'


def test_deserialize_with__validation_error_in_union_tries_next_member():
    calls = []

    def fail(value):
        calls.append(value)
        raise ValidationError('bad value')

    serializer = Serializer(Annotated[int, deserialize_with(fail)] | str)
    assert serializer.load('foo') == 'foo'
    assert calls == ['foo']
