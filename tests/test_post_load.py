from dataclasses import dataclass
from typing import Annotated, Any, Optional

import pytest
from serpyco_rs import Codec, ErrorItem, SchemaValidationError, Serializer
from serpyco_rs.metadata import CamelCase, MinLength, deserialize_with, post_load
from typing_extensions import TypeAliasType

from tests._codecs import dump_any, parametrize_codec_or_dict


def _load(t: Any, value: Any, codec: Optional[Codec] = None) -> Any:
    if codec is None:
        return Serializer(t).load(value)
    return Serializer(t, codec=codec).load(dump_any(codec, value))


def _load_errors(t: Any, value: Any, codec: Optional[Codec] = None) -> list[ErrorItem]:
    with pytest.raises(SchemaValidationError) as exc_info:
        _load(t, value, codec)
    return exc_info.value.errors


class Recorder:
    """Records every value it receives and returns it."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    def __call__(self, value: Any) -> Any:
        self.calls.append(value)
        return value


def _reject(value: Any) -> Any:
    raise ValueError('rejected')


def test_post_load__passes_loaded_value_through():
    check = Recorder()
    assert _load(Annotated[list[int], post_load(check)], [1, 2]) == [1, 2]
    assert check.calls == [[1, 2]]


@parametrize_codec_or_dict
def test_post_load__return_value_replaces_loaded_value(codec):
    assert _load(Annotated[str, post_load(lambda v: v.strip().lower())], '  Alice ', codec) == 'alice'


@parametrize_codec_or_dict
def test_post_load__raise_rejects_at_top_level(codec):
    assert _load_errors(Annotated[int, post_load(_reject)], 1, codec) == [
        ErrorItem(message='ValueError: rejected', instance_path='')
    ]


@parametrize_codec_or_dict
def test_post_load__raise_rejects_at_field_path(codec):
    @dataclass
    class Foo:
        name: Annotated[str, post_load(_reject)]

    assert _load_errors(Foo, {'name': 'a'}, codec) == [ErrorItem(message='ValueError: rejected', instance_path='name')]


@parametrize_codec_or_dict
def test_post_load__runs_after_constraints(codec):
    check = Recorder()
    errors = _load_errors(Annotated[list[int], MinLength(2), post_load(check)], [1], codec)
    assert errors == [ErrorItem(message='[1] has less than 2 items', instance_path='')]
    assert check.calls == []


@parametrize_codec_or_dict
def test_post_load__not_called_on_dump(codec):
    check = Recorder()
    Serializer(Annotated[int, post_load(check)], codec=codec).dump(1)
    assert check.calls == []


@parametrize_codec_or_dict
def test_post_load__sees_deserialize_with_result(codec):
    check = Recorder()
    assert _load(Annotated[int, deserialize_with(lambda v: v * 10), post_load(check)], 1, codec) == 10
    assert check.calls == [10]


def test_post_load__optional_is_called_with_none():
    check = Recorder()
    assert _load(Annotated[Optional[int], post_load(check)], None) is None
    assert check.calls == [None]


def test_post_load__string_annotation_keeps_hook():
    assert _load_errors(Annotated['int', post_load(_reject)], 1) == [
        ErrorItem(message='ValueError: rejected', instance_path='')
    ]


_Plus3 = Annotated[int, post_load(lambda v: v + 3)]
# The string resolves as a ForwardRef at describe time, with this module's globals.
_Times2OverPlus3 = TypeAliasType('_Times2OverPlus3', Annotated['_Plus3', post_load(lambda v: v * 2)])


def test_post_load__outer_hook_overrides_inner_through_forward_ref():
    assert _load(_Times2OverPlus3, 4) == 8


@dataclass
class _Item:
    x: int


def test_post_load__json_schema_has_no_extra_component():
    @dataclass
    class Foo:
        a: Annotated[_Item, CamelCase]
        b: Annotated[_Item, CamelCase, post_load(lambda v: v)]

    schemas = Serializer(Foo).get_json_schema()['components']['schemas']
    assert [name for name in schemas if name.startswith(f'{__name__}._Item')] == [f'{__name__}._Item']


@dataclass
class _Limit:
    """A callable plain (unhashable) dataclass."""

    max: int

    def __call__(self, value: int) -> int:
        if value > self.max:
            raise ValueError('too big')
        return value


def test_post_load__unhashable_callable_inside_optional():
    assert _load_errors(Optional[Annotated[int, post_load(_Limit(max=5))]], 6) == [
        ErrorItem(message='ValueError: too big', instance_path='')
    ]
