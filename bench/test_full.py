"""An object with a list of 1,000 small nested ones."""

from dataclasses import dataclass
from typing import Optional

import pytest
import serpyco_rs
from serpyco_rs import JSON, MSGPACK

from .utils import repeat


@dataclass
class Nested:
    name: str


@dataclass
class Dataclass:
    name: str
    value: int
    f: float
    b: bool
    nest: list[Nested]
    many: list[int]
    option: Optional[str] = None


test_object = Dataclass(
    name='Foo',
    value=42,
    f=12.34,
    b=True,
    nest=[Nested(name=f'Bar_{index}') for index in range(1000)],
    many=[1, 2, 3],
)
serializer = serpyco_rs.Serializer(Dataclass)
codecs = pytest.mark.parametrize('codec', [JSON, MSGPACK], ids=['json', 'msgpack'])


def test_dump(bench_or_check_refcount):
    serializer.dump(test_object)  # warmup
    bench_or_check_refcount.group = 'dump full'
    bench_or_check_refcount(repeat(lambda: serializer.dump(test_object), count=100))


def test_load_validate(bench_or_check_refcount):
    test_dict = serializer.dump(test_object)
    serializer.load(test_dict)  # warmup

    bench_or_check_refcount.group = 'load full with validate'
    bench_or_check_refcount(repeat(lambda: serializer.load(test_dict), count=100))


@codecs
def test_dump_to_bytes(bench_or_check_refcount, codec):
    codec_serializer = serpyco_rs.Serializer(Dataclass, codec=codec)
    codec_serializer.dump(test_object)  # warmup
    bench_or_check_refcount.group = 'dump full to bytes'
    bench_or_check_refcount(codec_serializer.dump, test_object)


@codecs
def test_load_from_bytes(bench_or_check_refcount, codec):
    codec_serializer = serpyco_rs.Serializer(Dataclass, codec=codec)
    data = codec_serializer.dump(test_object)
    codec_serializer.load(data)  # warmup
    bench_or_check_refcount.group = 'load full from bytes'
    bench_or_check_refcount(codec_serializer.load, data)


@pytest.mark.skip(reason='Need fix refcount leak')
def test_create_serializer(bench_or_check_refcount):
    bench_or_check_refcount.group = 'create serializer'
    bench_or_check_refcount(repeat(lambda: serpyco_rs.Serializer(Dataclass), count=100))
