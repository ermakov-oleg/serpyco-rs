"""`Sequence[T]` / `Mapping[K, V]` dump any sequence / mapping; `list[T]` / `dict[K, V]` stay strict (#324)."""

from collections import OrderedDict, UserList, deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Any, Optional, Union

import pytest

from serpyco_rs import SchemaValidationError, Serializer
from serpyco_rs.metadata import Flatten, OmitNone

from tests._codecs import as_python, parametrize_codec, parametrize_codec_or_dict


def make(t, codec):
    return Serializer(t) if codec is None else Serializer(t, codec=codec)


def dump_error(serializer, value) -> str:
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.dump(value)
    [error] = exc_info.value.errors
    return error.message


class MySequence(Sequence[int]):
    def __init__(self, *items: int) -> None:
        self._items = items

    def __getitem__(self, index):  # type: ignore[no-untyped-def]
        return self._items[index]

    def __len__(self) -> int:
        return len(self._items)


class MyMapping(Mapping[str, int]):
    def __init__(self, **items: int) -> None:
        self._items = items

    def __getitem__(self, key: str) -> int:
        return self._items[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    'value',
    [[1, 2], (1, 2), range(1, 3), deque([1, 2]), UserList([1, 2]), MySequence(1, 2)],
    ids=lambda v: type(v).__name__,
)
def test_sequence_dumps_any_sequence(codec, value):
    assert as_python(codec, make(Sequence[int], codec).dump(value)) == [1, 2]


# The dict path does not type-check scalars on dump, so only codecs see this.
@parametrize_codec
def test_sequence_dump_validates_items_of_non_list(codec):
    assert dump_error(make(Sequence[Optional[int]], codec), ('x',)) == '"x" is not of type "integer"'


@parametrize_codec_or_dict
@pytest.mark.parametrize('value', ['ab', b'ab', bytearray(b'ab'), memoryview(b'ab'), {1, 2}, iter([1, 2]), 1])
def test_sequence_rejects_strings_and_non_sequences(codec, value):
    assert dump_error(make(Sequence[Any], codec), value) == f'"{value}" is not of type "sequence"'


@parametrize_codec_or_dict
def test_list_stays_strict(codec):
    assert dump_error(make(list[int], codec), (1, 2)) == '"(1, 2)" is not of type "list"'


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    'value',
    [{'a': 1}, OrderedDict(a=1), MappingProxyType({'a': 1}), MyMapping(a=1), MappingProxyType(MyMapping(a=1))],
    ids=['dict', 'OrderedDict', 'proxy', 'MyMapping', 'proxy-over-MyMapping'],
)
def test_mapping_dumps_any_mapping(codec, value):
    assert as_python(codec, make(Mapping[str, int], codec).dump(value)) == {'a': 1}


@parametrize_codec_or_dict
def test_mapping_dump_omits_none_from_non_dict(codec):
    serializer = make(Annotated[Mapping[str, Optional[int]], OmitNone], codec)
    assert as_python(codec, serializer.dump(MappingProxyType({'a': 1, 'b': None}))) == {'a': 1}


@parametrize_codec_or_dict
@pytest.mark.parametrize('value', [[('a', 1)], 'ab', 1])
def test_mapping_rejects_non_mappings(codec, value):
    assert dump_error(make(Mapping[str, Any], codec), value) == f'"{value}" is not of type "mapping"'


@parametrize_codec_or_dict
def test_dict_stays_strict(codec):
    assert dump_error(make(dict[str, int], codec), MappingProxyType({'a': 1})) == '"{\'a\': 1}" is not of type "dict"'


@dataclass
class Request:
    items: Sequence[str]
    data: Mapping[str, Any]


@parametrize_codec_or_dict
def test_dataclass_fields_roundtrip(codec):
    serializer = make(Request, codec)
    dumped = serializer.dump(Request(items=('x', 'y'), data=MappingProxyType({'k': 'v'})))
    assert as_python(codec, dumped) == {'items': ['x', 'y'], 'data': {'k': 'v'}}
    loaded = serializer.load(dumped)
    # Load keeps producing the concrete containers.
    assert loaded == Request(items=['x', 'y'], data={'k': 'v'})
    assert type(loaded.items) is list
    assert type(loaded.data) is dict


def test_dict_path_load_stays_strict():
    with pytest.raises(SchemaValidationError):
        Serializer(Sequence[int]).load((1, 2))
    with pytest.raises(SchemaValidationError):
        Serializer(Mapping[str, int]).load(MappingProxyType({'a': 1}))


@parametrize_codec_or_dict
def test_sequence_in_union_does_not_take_str(codec):
    serializer = make(Union[Sequence[str], str], codec)
    assert as_python(codec, serializer.dump('ab')) == 'ab'
    assert as_python(codec, serializer.dump(('a', 'b'))) == ['a', 'b']


@dataclass
class Label:
    name: str


@parametrize_codec_or_dict
def test_abstract_containers_after_scalar_in_union(codec):
    assert as_python(codec, make(Union[str, Sequence[Label]], codec).dump((Label('x'),))) == [{'name': 'x'}]
    proxy = MappingProxyType({'a': Label('y')})
    assert as_python(codec, make(Union[str, Mapping[str, Label]], codec).dump(proxy)) == {'a': {'name': 'y'}}


@dataclass
class WithExtra:
    a: int
    extra: Annotated[Mapping[str, Any], Flatten]


@parametrize_codec_or_dict
def test_flattened_mapping_from_mapping_proxy(codec):
    dumped = make(WithExtra, codec).dump(WithExtra(a=1, extra=MappingProxyType({'b': 2})))
    assert as_python(codec, dumped) == {'a': 1, 'b': 2}


class BrokenSequence(MySequence):
    def __getitem__(self, index):  # type: ignore[no-untyped-def]
        raise KeyError('boom')


@parametrize_codec
def test_user_sequence_error_propagates(codec):
    with pytest.raises(KeyError, match='boom'):
        make(Sequence[int], codec).dump(BrokenSequence(1))


class CopyFailsMapping(MyMapping):
    def copy(self):  # type: ignore[no-untyped-def]
        raise KeyError('boom')


@parametrize_codec_or_dict
def test_mapping_proxy_copy_error_propagates(codec):
    with pytest.raises(KeyError, match='boom'):
        make(Mapping[str, int], codec).dump(MappingProxyType(CopyFailsMapping(a=1)))


class NoIterTuple(tuple):  # type: ignore[type-arg]
    def __iter__(self):  # type: ignore[no-untyped-def]
        raise AssertionError('tuple must be read in place, not copied through iteration')


@parametrize_codec_or_dict
def test_tuple_dump_reads_items_in_place(codec):
    assert as_python(codec, make(Sequence[int], codec).dump(NoIterTuple((1, 2)))) == [1, 2]
