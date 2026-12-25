import enum
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal, Optional, Union

import pytest
from typing_extensions import TypedDict

from serpyco_rs import JSON, MSGPACK, Codec, Serializer
from serpyco_rs.metadata import Discriminator, MaxLength, MinLength

from .utils import repeat


# One codec per supported byte format. Adding msgpack later is exactly one entry
# here — every benchmark below is already parametrized over this list, and each
# id is derived from the codec itself, so `[json]` keeps its id and CodSpeed
# history when `[msgpack]` shows up alongside it.
CODECS = [JSON, MSGPACK]


def _codec_id(codec: Codec) -> str:
    return codec._name


parametrize_codec = pytest.mark.parametrize('codec', CODECS, ids=_codec_id)


@parametrize_codec
def test_dump_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(float, codec=codec)
    bench_or_check_refcount.group = 'simple_types (codec)'
    bench_or_check_refcount(repeat(lambda: serializer.dump(1)))


@parametrize_codec
def test_load_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(int, codec=codec)
    bench_or_check_refcount.group = 'simple_types (codec)'
    raw = serializer.dump(1)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_optional(bench_or_check_refcount, codec):
    serializer = Serializer(Optional[int], codec=codec)

    bench_or_check_refcount.group = 'optional (codec)'

    def inner():
        serializer.dump(1)
        serializer.dump(None)

    bench_or_check_refcount(repeat(inner))


@parametrize_codec
def test_load_optional(bench_or_check_refcount, codec):
    serializer = Serializer(Optional[int], codec=codec)

    bench_or_check_refcount.group = 'optional (codec)'

    raw1 = serializer.dump(1)
    raw_none = serializer.dump(None)

    def inner():
        serializer.load(raw1)
        serializer.load(raw_none)

    bench_or_check_refcount(repeat(inner))


@parametrize_codec
def test_dump_list_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(list[int], codec=codec)
    bench_or_check_refcount.group = 'list (codec)'
    data = list(range(1000))
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_list_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(list[int], codec=codec)
    bench_or_check_refcount.group = 'list (codec)'
    data = list(range(1000))
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


# Every scalar wire type gets its own list case: each hits a dedicated encoder
# and format path (floats: fixed-width f64 vs text; strings: escaping vs
# length-prefix; bools: single-marker), so `list[int]` cannot stand in for
# them. This doubles as PGO input — ci-pgo-collect runs this file, and a
# profile that never sees a type skews inlining against it.
@parametrize_codec
def test_dump_list_float(bench_or_check_refcount, codec):
    serializer = Serializer(list[float], codec=codec)
    bench_or_check_refcount.group = 'list_float (codec)'
    data = [i * 1.5 for i in range(1000)]
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_list_float(bench_or_check_refcount, codec):
    serializer = Serializer(list[float], codec=codec)
    bench_or_check_refcount.group = 'list_float (codec)'
    data = [i * 1.5 for i in range(1000)]
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_list_str(bench_or_check_refcount, codec):
    serializer = Serializer(list[str], codec=codec)
    bench_or_check_refcount.group = 'list_str (codec)'
    data = [f'string-number-{i}' for i in range(1000)]
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_list_str(bench_or_check_refcount, codec):
    serializer = Serializer(list[str], codec=codec)
    bench_or_check_refcount.group = 'list_str (codec)'
    data = [f'string-number-{i}' for i in range(1000)]
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


_WORDS_RU = 'квартира светлая просторная ремонт вид на парк метро рядом школа парковка балкон'.split()


@parametrize_codec
def test_load_list_str_non_ascii(bench_or_check_refcount, codec):
    # Short titles and longer multi-line descriptions: non-ASCII text takes its own
    # validation and str-building path (#319).
    serializer = Serializer(list[str], codec=codec)
    bench_or_check_refcount.group = 'list_str (codec)'
    data = [
        ' '.join(_WORDS_RU[(i + j) % len(_WORDS_RU)] for j in range(2 if i % 2 else 12)).replace(' вид', '\nвид')
        for i in range(1000)
    ]
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_list_str_constrained(bench_or_check_refcount, codec):
    serializer = Serializer(
        Annotated[list[Annotated[str, MinLength(1), MaxLength(64)]], MinLength(1), MaxLength(10_000)], codec=codec
    )
    bench_or_check_refcount.group = 'list_str (codec)'
    data = [f'string-number-{i}' for i in range(1000)]
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_list_str_pattern(bench_or_check_refcount, codec):
    from serpyco_rs.metadata import Pattern

    serializer = Serializer(list[Annotated[str, Pattern(r'^string-number-\d+$')]], codec=codec)
    bench_or_check_refcount.group = 'list_str (codec)'
    data = [f'string-number-{i}' for i in range(1000)]
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_list_str_post_load(bench_or_check_refcount, codec):
    from serpyco_rs.metadata import post_load

    serializer = Serializer(list[Annotated[str, post_load(str.strip)]], codec=codec)
    bench_or_check_refcount.group = 'list_str (codec)'
    data = [f'string-number-{i}' for i in range(1000)]
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_list_bool(bench_or_check_refcount, codec):
    serializer = Serializer(list[bool], codec=codec)
    bench_or_check_refcount.group = 'list_bool (codec)'
    data = [True, False] * 500
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_list_bool(bench_or_check_refcount, codec):
    serializer = Serializer(list[bool], codec=codec)
    bench_or_check_refcount.group = 'list_bool (codec)'
    data = [True, False] * 500
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


# bytes is msgpack-only: JSON has no binary value and rejects bytes at dump.
@pytest.mark.parametrize('codec', [MSGPACK], ids=_codec_id)
def test_dump_bytes(bench_or_check_refcount, codec):
    serializer = Serializer(bytes, codec=codec)
    bench_or_check_refcount.group = 'bytes (codec)'
    data = bytes(range(256)) * 3  # small enough for the malloc thread cache: larger blocks cost by heap layout
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@pytest.mark.parametrize('codec', [MSGPACK], ids=_codec_id)
def test_load_bytes(bench_or_check_refcount, codec):
    serializer = Serializer(bytes, codec=codec)
    bench_or_check_refcount.group = 'bytes (codec)'
    data = bytes(range(256)) * 3  # small enough for the malloc thread cache: larger blocks cost by heap layout
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_small_list_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(list[int], codec=codec)
    bench_or_check_refcount.group = 'small_list (codec)'
    data = list(range(10))
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_small_list_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(list[int], codec=codec)
    bench_or_check_refcount.group = 'small_list (codec)'
    data = list(range(10))
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_tuple_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(tuple[int, str, bool], codec=codec)
    bench_or_check_refcount.group = 'tuple (codec)'
    bench_or_check_refcount(repeat(lambda: serializer.dump((123, 'foo', True))))


@parametrize_codec
def test_load_tuple_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(tuple[int, str, bool], codec=codec)
    bench_or_check_refcount.group = 'tuple (codec)'
    raw = serializer.dump((123, 'foo', True))
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_dict_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(dict[str, int], codec=codec)
    bench_or_check_refcount.group = 'dict (codec)'
    data = {str(i): i for i in range(1000)}
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_dump_dict_dataclass_value(bench_or_check_refcount, codec):
    @dataclass
    class Foo:
        foo: int

    serializer = Serializer(dict[str, Foo], codec=codec)
    bench_or_check_refcount.group = 'dict (codec)'
    data = {str(i): Foo(i) for i in range(12)}
    bench_or_check_refcount(repeat(lambda: serializer.dump(data), count=100))


@parametrize_codec
def test_load_dict_simple_types(bench_or_check_refcount, codec):
    serializer = Serializer(dict[str, int], codec=codec)
    bench_or_check_refcount.group = 'dict (codec)'
    data = {str(i): i for i in range(1000)}
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_dict_constrained(bench_or_check_refcount, codec):
    serializer = Serializer(Annotated[dict[str, int], MinLength(1), MaxLength(10_000)], codec=codec)
    bench_or_check_refcount.group = 'dict (codec)'
    data = {str(i): i for i in range(1000)}
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_uuid(bench_or_check_refcount, codec):
    serializer = Serializer(uuid.UUID, codec=codec)
    bench_or_check_refcount.group = 'uuid (codec)'
    data = uuid.uuid4()
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_uuid(bench_or_check_refcount, codec):
    serializer = Serializer(uuid.UUID, codec=codec)
    bench_or_check_refcount.group = 'uuid (codec)'
    data = uuid.uuid4()
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_date(bench_or_check_refcount, codec):
    serializer = Serializer(date, codec=codec)
    bench_or_check_refcount.group = 'date (codec)'
    data = date.today()
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_date(bench_or_check_refcount, codec):
    serializer = Serializer(date, codec=codec)
    bench_or_check_refcount.group = 'date (codec)'
    data = date.today()
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_time(bench_or_check_refcount, codec):
    serializer = Serializer(time, codec=codec)
    bench_or_check_refcount.group = 'time (codec)'
    data = datetime.now().time()
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_time(bench_or_check_refcount, codec):
    serializer = Serializer(time, codec=codec)
    bench_or_check_refcount.group = 'time (codec)'
    data = datetime.now().time()
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_datetime(bench_or_check_refcount, codec):
    serializer = Serializer(datetime, codec=codec)
    bench_or_check_refcount.group = 'datetime (codec)'
    data = datetime.now()
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_datetime(bench_or_check_refcount, codec):
    serializer = Serializer(datetime, codec=codec)
    bench_or_check_refcount.group = 'datetime (codec)'
    data = datetime.now()
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_decimal(bench_or_check_refcount, codec):
    serializer = Serializer(Decimal, codec=codec)
    bench_or_check_refcount.group = 'decimal (codec)'
    data = Decimal('1.3')
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_decimal(bench_or_check_refcount, codec):
    serializer = Serializer(Decimal, codec=codec)
    bench_or_check_refcount.group = 'decimal (codec)'
    data = Decimal('1.3')
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


class FooEunm(enum.Enum):
    foo = 'foo'
    bar = 'bar'


@parametrize_codec
def test_dump_enum(bench_or_check_refcount, codec):
    serializer = Serializer(FooEunm, codec=codec)
    bench_or_check_refcount.group = 'enum (codec)'
    data = FooEunm.bar
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_enum(bench_or_check_refcount, codec):
    serializer = Serializer(FooEunm, codec=codec)
    bench_or_check_refcount.group = 'enum (codec)'
    data = FooEunm.foo
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_list_literal(bench_or_check_refcount, codec):
    serializer = Serializer(list[Literal['foo', 'bar', 1, 2, True]], codec=codec)
    bench_or_check_refcount.group = 'literal (codec)'
    data = ['foo', 'bar', 1, 2, True] * 200
    raw = Serializer(Any, codec=codec).dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_list_literal(bench_or_check_refcount, codec):
    serializer = Serializer(list[Literal['foo', 'bar', 1, 2, True]], codec=codec)
    bench_or_check_refcount.group = 'literal (codec)'
    data = ['foo', 'bar', 1, 2, True] * 200
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@dataclass
class FooDataclass:
    foo: int
    bar: str


@parametrize_codec
def test_dump_dataclass(bench_or_check_refcount, codec):
    serializer = Serializer(FooDataclass, codec=codec)
    bench_or_check_refcount.group = 'dataclass (codec)'
    data = FooDataclass(foo=1, bar='2')
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_dataclass(bench_or_check_refcount, codec):
    serializer = Serializer(FooDataclass, codec=codec)
    bench_or_check_refcount.group = 'dataclass (codec)'
    data = FooDataclass(foo=1, bar='2')
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


class FooTypedDict(TypedDict):
    foo: int
    bar: str


# TypedDict shares the streaming object algorithm with dataclasses but is a
# separate monomorphization (different sink), so it needs its own profile entry.
@parametrize_codec
def test_dump_typed_dict(bench_or_check_refcount, codec):
    serializer = Serializer(FooTypedDict, codec=codec)
    bench_or_check_refcount.group = 'typed_dict (codec)'
    data: FooTypedDict = {'foo': 1, 'bar': '2'}
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_typed_dict(bench_or_check_refcount, codec):
    serializer = Serializer(FooTypedDict, codec=codec)
    bench_or_check_refcount.group = 'typed_dict (codec)'
    data: FooTypedDict = {'foo': 1, 'bar': '2'}
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


# Any exercises the schema-less bridge (write_any/parse_any) — the path taken
# by Any fields, CustomType payloads, and unknown keys under Flatten.
@parametrize_codec
def test_dump_any(bench_or_check_refcount, codec):
    serializer = Serializer(Any, codec=codec)
    bench_or_check_refcount.group = 'any (codec)'
    data = {'nums': [1.5, 2, None], 'nested': {'a': [True, 'x', 3.25]}, 'n': 42}
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_any(bench_or_check_refcount, codec):
    serializer = Serializer(Any, codec=codec)
    bench_or_check_refcount.group = 'any (codec)'
    data = {'nums': [1.5, 2, None], 'nested': {'a': [True, 'x', 3.25]}, 'n': 42}
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@dataclass
class Node:
    value: str
    next: Optional['Node'] = None


@dataclass
class Root:
    head: Node


@parametrize_codec
def test_dump_recursive(bench_or_check_refcount, codec):
    serializer = Serializer(Root, codec=codec)
    bench_or_check_refcount.group = 'recursive (codec)'
    data = Root(
        head=Node(
            value='1',
            next=Node(value='2'),
        ),
    )
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_load_recursive(bench_or_check_refcount, codec):
    serializer = Serializer(Root, codec=codec)
    bench_or_check_refcount.group = 'recursive (codec)'
    data = Root(
        head=Node(
            value='1',
            next=Node(value='2'),
        ),
    )
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_dump_union(bench_or_check_refcount, codec):
    @dataclass
    class Foo:
        foo: int

    serializer = Serializer(Union[int, Foo], codec=codec)
    data = Foo(foo=1)
    bench_or_check_refcount.group = 'union (codec)'
    bench_or_check_refcount(repeat(lambda: serializer.dump(data)))


@parametrize_codec
def test_dump_discriminated_union(bench_or_check_refcount, codec):
    @dataclass
    class Text:
        type: Literal['text']
        text: str

    @dataclass
    class Image:
        type: Literal['image']
        url: str

    serializer = Serializer(Annotated[Union[Text, Image], Discriminator('type')], codec=codec)
    text = Text(type='text', text='hello')
    image = Image(type='image', url='https://x/1.png')
    bench_or_check_refcount.group = 'union (codec)'

    def inner():
        serializer.dump(text)
        serializer.dump(image)

    bench_or_check_refcount(repeat(inner))


@dataclass
class TreeLeaf:
    type: Literal['leaf']
    text: str


@dataclass
class TreeNode:
    type: Literal['node']
    children: list[Annotated[Union['TreeNode', TreeLeaf], Discriminator('type')]]


@parametrize_codec
def test_load_discriminated_union_nested(bench_or_check_refcount, codec):
    serializer = Serializer(TreeNode, codec=codec)
    data = TreeNode(type='node', children=[])
    for _ in range(20):
        data = TreeNode(type='node', children=[TreeLeaf(type='leaf', text='hello'), data])
    bench_or_check_refcount.group = 'union (codec)'
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_union(bench_or_check_refcount, codec):
    @dataclass
    class Foo:
        foo: int

    serializer = Serializer(Union[int, Foo], codec=codec)
    data = Foo(foo=1)
    bench_or_check_refcount.group = 'union (codec)'
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_union_miss_first(bench_or_check_refcount, codec):
    # Both members accept a number, so the first one is tried and misses: this measures the miss cost.
    serializer = Serializer(Union[Literal[0], int], codec=codec)
    data = 42
    bench_or_check_refcount.group = 'union (codec)'
    raw = serializer.dump(data)
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))


@parametrize_codec
def test_load_union_deep_miss(bench_or_check_refcount, codec):
    @dataclass
    class Item:
        v: int

    @dataclass
    class A:
        items: list[Item]

    @dataclass
    class B:
        items: list[dict[str, str]]

    # A fails deep inside (items/0/v), B accepts — measures the cost of a nested miss.
    serializer = Serializer(Union[A, B], codec=codec)
    data = {'items': [{'v': 'x'}]}
    bench_or_check_refcount.group = 'union (codec)'
    raw = serializer.dump(Serializer(Union[A, B]).load(data))
    bench_or_check_refcount(repeat(lambda: serializer.load(raw)))
