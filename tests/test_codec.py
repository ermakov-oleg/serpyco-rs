import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from decimal import Decimal
from enum import Enum, IntEnum
from ipaddress import IPv4Address
from typing import Annotated, Any, Generic, Literal, Optional, TypeVar, Union

import pytest
from typing_extensions import NotRequired, TypedDict

import serpyco_rs
from serpyco_rs import JSON, MSGPACK, SchemaValidationError, Serializer, ValidationError
from serpyco_rs._impl import ErrorItem
from serpyco_rs._custom_types import CustomType
from serpyco_rs.metadata import Alias, CustomEncoder, Discriminator, Flatten, Max, MaxLength, Min, MinLength, Pattern

from tests._codecs import as_python, dump_any, load_any, parametrize_codec, parametrize_codec_or_dict


class Color(Enum):
    RED = 'red'
    GREEN = 'green'


@dataclass
class Inner:
    name: str
    score: float


@dataclass
class Everything:
    an_int: int
    a_str: str
    a_float: float
    a_bool: bool
    a_none: Optional[int]
    a_list: list[int]
    a_dict: dict[str, int]
    a_tuple: tuple[int, str]
    a_decimal: Decimal
    a_uuid: uuid.UUID
    a_date: date
    a_time: time
    a_datetime: datetime
    an_enum: Color
    an_any: Any
    nested: Inner
    with_default: int = 5
    items: list[Inner] = field(default_factory=list)


EVERYTHING = Everything(
    an_int=42,
    a_str='hello "world"\n',
    a_float=1.5,
    a_bool=True,
    a_none=None,
    a_list=[1, 2, 3],
    a_dict={'a': 1},
    a_tuple=(1, 'x'),
    a_decimal=Decimal('1.100'),
    a_uuid=uuid.UUID('12345678-1234-5678-1234-567812345678'),
    a_date=date(2026, 7, 23),
    a_time=time(12, 30, 0),
    a_datetime=datetime(2026, 7, 23, 12, 30, 0, tzinfo=timezone.utc),
    an_enum=Color.RED,
    an_any={'nested': [1, 'two', None, {'deep': True}]},
    nested=Inner(name='inner', score=0.5),
    items=[Inner(name='a', score=1.0), Inner(name='b', score=2.0)],
)


T = TypeVar('T')


@dataclass
class GenericBox(Generic[T]):
    value: Optional[T] = None
    path: Optional[str] = None


@dataclass
class Pair:
    q: str
    w: int


@dataclass
class Node:
    value: str
    next: Optional['Node'] = None


@dataclass
class Root:
    head: Node


class MovieTD(TypedDict):
    name: str
    year: int


@dataclass
class Outer:
    inner: Inner


# CustomType needs a custom_type_resolver kwarg the parametrized signature can't pass,
# so the sweep uses CustomEncoder instead; test_custom_type_resolver_parity covers CustomType.
UpperStr = Annotated[str, CustomEncoder(serialize=str.upper, deserialize=str.lower)]


@dataclass
class UP:
    name: str
    score: float


@dataclass
class UA:
    a: int


@dataclass
class UB:
    b: str


@dataclass
class UCat:
    kind: Literal['cat']
    meow: str


@dataclass
class UDog:
    kind: Literal['dog']
    bark: str


PetT = Annotated[Union[UCat, UDog], Discriminator('kind')]


PARITY_CASES: list[tuple[Any, Any]] = [
    # scalars
    (int, 42),
    (int, -(2**63)),  # i64 lower boundary
    (Any, 2**63),  # exercises MessagePack's unsigned-integer range
    (float, 1.5),
    (float, 3.14),  # shortest repr must round-trip bit-identically
    (str, 'hello "world"\n'),
    (str, 'cyrillic ш and control \x1f'),
    (bool, True),
    (bool, False),
    (Optional[int], None),
    (Optional[int], 7),
    # stdlib scalar types
    (Decimal, Decimal('1.100')),  # precision preserved via raw number text
    (uuid.UUID, uuid.UUID('12345678-1234-5678-1234-567812345678')),
    (date, date(2026, 7, 23)),
    (time, time(12, 30, 0)),
    (datetime, datetime(2026, 7, 23, 12, 30, 0, tzinfo=timezone.utc)),
    # enums and literals
    (Color, Color.RED),
    (Color, Color.GREEN),
    (Literal['foo', 'bar'], 'foo'),
    # containers
    (list[int], [1, 2, 3]),
    (dict[str, int], {'a': 1, 'b': 2}),
    (tuple[int, str], (1, 'x')),  # tuple -> list on the wire, tuple back
    (tuple[int, str, float], (1, 'x', 0.5)),
    (list[dict[str, list[int]]], [{'a': [1, 2]}, {'b': []}]),
    (Optional[list[Optional[int]]], [1, None, 2]),
    (Optional[list[Optional[int]]], None),
    # dataclasses, generics, recursion
    (Inner, Inner(name='inner', score=0.5)),
    (Everything, EVERYTHING),
    (GenericBox[bool], GenericBox(value=True, path='some_path')),
    (GenericBox[Pair], GenericBox(value=Pair(q='q', w=1), path='p')),
    (GenericBox[int], GenericBox(value=1)),
    (Node, Node(value='1', next=Node(value='2'))),
    (Root, Root(head=Node(value='a', next=None))),
    # TypedDict and custom encoder
    (MovieTD, {'name': 'Blade Runner', 'year': 1982}),
    (UpperStr, 'abc'),
]


# Untagged-union dump is quirky by design (dict path returns the object unchanged, and
# can even raise for A|B), so unions get round-trip parity only, never dump-equality.
ROUNDTRIP_ONLY_CASES: list[tuple[Any, Any]] = [
    (int | str, 5),
    (int | str, 'hello'),
    (int | UP, UP(name='n', score=1.5)),  # entity as the second member
    (int | UP, 7),
    (UA | UB, UA(a=1)),
    (UA | UB, UB(b='x')),
    (PetT, UCat(kind='cat', meow='m')),
    (PetT, UDog(kind='dog', bark='woof')),
]


# Single-invalid-field cases only (wire order vs field order never matters). Excluded:
# union all-fail (naming counter, see test_union_all_fail_parity), big-int-for-plain-int
# and float-for-int (deliberate divergences — see test_int_rejects_float_for_int_message_divergence).
ERROR_PARITY_CASES: list[tuple[Any, Any]] = [
    (int, '1'),  # wrong scalar type
    (str, 1),
    (list[int], [2, 3, 'foo']),  # element error, index in path
    (dict[str, int], {'foo': 1, 'bar': '2'}),  # value error, key in path
    (Inner, {'name': 'x'}),  # missing required field
    (Outer, {'inner': {'name': 'x', 'score': 'notfloat'}}),  # nested field error
    # bounds
    (Annotated[int, Min(10), Max(100)], 1),
    (Annotated[int, Min(10), Max(100)], 101),
    (Annotated[str, MinLength(6), MaxLength(8)], 'hi'),
    (Annotated[str, MinLength(6), MaxLength(8)], 'hello world'),
    (Color, 'blue'),  # not an enum member
    (Literal['foo', 'bar'], 1),
    # tuple arity and element type
    (tuple[int, str], [1, 2]),
    (tuple[int, str], [1]),
    (tuple[int, str], [1, 'x', 3]),
]


# ==============================================================================
# Codec-agnostic tests: parametrized over every codec in `tests/_codecs.py`. Wire bytes
# go through `dump_any`/`load_any` so nothing here assumes JSON's grammar; tests
# that genuinely need JSON's own syntax live in the JSON-specific section below.
# ==============================================================================


def test_decode_error_exported():
    assert issubclass(serpyco_rs.DecodeError, ValueError)


def test_codec_is_not_an_extension_point():
    # Format ids live in the Rust core, so a subclass fails at class definition with a
    # clear message instead of AttributeError/ValueError at the first dump.
    with pytest.raises(TypeError, match='not an extension point'):

        class MyCodec(serpyco_rs.Codec):
            pass


@parametrize_codec
def test_dump_codec_roundtrip(codec):
    s = Serializer(Everything)
    data = s.dump(EVERYTHING, codec=codec)
    assert isinstance(data, bytes)
    assert s.load(data, codec=codec) == EVERYTHING


@parametrize_codec
def test_dump_codec_matches_dict_path(codec):
    s = Serializer(Everything)
    assert load_any(codec, s.dump(EVERYTHING, codec=codec)) == s.dump(EVERYTHING)


@parametrize_codec
def test_codec_in_constructor(codec):
    s = Serializer(Everything, codec=codec)
    data = s.dump(EVERYTHING)
    assert isinstance(data, bytes)
    assert s.load(data) == EVERYTHING


@parametrize_codec
def test_load_codec_accepts_bytes_bytearray_memoryview(codec):
    s = Serializer(Inner, codec=codec)
    raw = s.dump(Inner(name='x', score=1.0))
    for variant in (raw, bytearray(raw), memoryview(raw)):
        assert s.load(variant) == Inner(name='x', score=1.0)


@parametrize_codec
def test_per_call_codec_overrides_instance(codec):
    s = Serializer(Inner)
    assert isinstance(s.dump(Inner(name='x', score=1.0), codec=codec), bytes)
    assert isinstance(s.dump(Inner(name='x', score=1.0)), dict)


@pytest.mark.parametrize(('codec', 'big'), [(JSON, 2**100), (MSGPACK, 2**63)], ids=['json', 'msgpack'])
def test_big_int_roundtrip(codec, big):
    s = Serializer(int, codec=codec)
    assert s.load(s.dump(big)) == big
    assert load_any(codec, s.dump(big)) == big


# msgpack cannot encode ints beyond u64 / below i64, so the wire value differs per codec.
parametrize_big_int = pytest.mark.parametrize(
    ('codec', 'big'), [(JSON, 2**100), (MSGPACK, 2**63)], ids=['json', 'msgpack']
)


@parametrize_big_int
def test_big_int_load__only_min_bound_accepts(codec, big):
    s = Serializer(Annotated[int, Min(0)], codec=codec)
    assert s.load(dump_any(codec, big)) == big


@parametrize_big_int
def test_big_int_load__bounded_raises_schema_error(codec, big):
    s = Serializer(Annotated[int, Min(0), Max(100)], codec=codec)
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, big))
    assert e.value.errors == [ErrorItem(message=f'{big} is greater than the maximum of 100', instance_path='')]


def test_big_negative_int_load__json():
    big = -(2**63) - 1
    assert Serializer(Annotated[int, Max(100)], codec=JSON).load(dump_any(JSON, big)) == big
    with pytest.raises(SchemaValidationError) as e:
        Serializer(Annotated[int, Min(0), Max(100)], codec=JSON).load(dump_any(JSON, big))
    assert e.value.errors == [ErrorItem(message=f'{big} is less than the minimum of 0', instance_path='')]


@pytest.mark.parametrize(('codec', 'big'), [(JSON, 10**400), (MSGPACK, 2**63)], ids=['json', 'msgpack'])
def test_big_int_on_float_field(codec, big):
    assert Serializer(float, codec=codec).load(dump_any(codec, big)) == big
    with pytest.raises(SchemaValidationError) as e:
        Serializer(Annotated[float, Max(1.5)], codec=codec).load(dump_any(codec, big))
    # msgpack's 2**63 fits f64, so its message renders the float; JSON's 10**400 renders the int.
    assert 'is greater than the maximum of 1.5' in e.value.errors[0].message


@parametrize_big_int
def test_big_int_on_decimal_field(codec, big):
    assert Serializer(Decimal, codec=codec).load(dump_any(codec, big)) == Decimal(big)
    with pytest.raises(SchemaValidationError):
        Serializer(Annotated[Decimal, Max(100)], codec=codec).load(dump_any(codec, big))


@parametrize_codec
def test_trailing_garbage_on_valid_doc_raises_decode_error(codec):
    s = Serializer(Inner, codec=codec)
    valid = s.dump(Inner(name='x', score=1.0))
    with pytest.raises(serpyco_rs.DecodeError):
        s.load(valid + b' trailing')


@parametrize_codec
def test_schema_invalid_wellformed_raises_schema_error(codec):
    s = Serializer(Inner, codec=codec)
    with pytest.raises(SchemaValidationError):
        s.load(dump_any(codec, {'a': 1}))


@parametrize_codec
def test_schema_error_has_same_instance_path(codec):
    s = Serializer(Everything)
    good = s.dump(EVERYTHING)
    good['nested'] = {'name': 'x', 'score': 'not a float'}
    with pytest.raises(SchemaValidationError) as dict_err:
        s.load(good)
    with pytest.raises(SchemaValidationError) as codec_err:
        s.load(dump_any(codec, good), codec=codec)
    assert [(e.message, e.instance_path) for e in codec_err.value.errors] == [
        (e.message, e.instance_path) for e in dict_err.value.errors
    ]


def test_bytes_field_dump_raises_for_json():
    s = Serializer(bytes, codec=JSON)
    with pytest.raises(ValidationError):
        s.dump(b'raw')


@parametrize_codec
def test_scalar_edges(codec):
    s_int = Serializer(int, codec=codec)
    assert s_int.load(dump_any(codec, -(2**63))) == -(2**63)

    with pytest.raises(SchemaValidationError):
        s_int.load(dump_any(codec, 1.5))  # float is not a valid int -> schema error, not DecodeError

    s_float = Serializer(float, codec=codec)
    # integer wire value in a float field returns an int, exactly like the dict path
    dict_result = Serializer(float).load(1)
    codec_result = s_float.load(dump_any(codec, 1))
    assert codec_result == dict_result
    assert type(codec_result) is type(dict_result)
    assert s_float.load(dump_any(codec, 1.5)) == 1.5
    assert type(s_float.load(dump_any(codec, 1.5))) is float

    s_str = Serializer(str, codec=codec)
    assert s_str.load(s_str.dump('cyrillic sh and \x1f')) == 'cyrillic sh and \x1f'

    s_dt = Serializer(datetime, codec=codec)
    val = datetime(2026, 7, 23, 12, 0, 0, tzinfo=timezone.utc)
    assert s_dt.load(s_dt.dump(val)) == val

    s_dec = Serializer(Decimal, codec=codec)
    assert s_dec.load(dump_any(codec, '1.100')) == Decimal('1.100')


@parametrize_codec
def test_containers_deep(codec):
    s = Serializer(list[dict[str, list[int]]], codec=codec)
    val = [{'a': [1, 2]}, {'b': []}]
    assert s.load(s.dump(val)) == val

    s2 = Serializer(tuple[int, str, float], codec=codec)
    assert s2.load(s2.dump((1, 'x', 0.5))) == (1, 'x', 0.5)

    s3 = Serializer(dict[str, int], codec=codec)
    assert load_any(codec, s3.dump({'k': 1})) == {'k': 1}
    assert s3.load(dump_any(codec, {'k': 1})) == {'k': 1}


@parametrize_codec
def test_array_element_error_path(codec):
    s = Serializer(list[int], codec=codec)
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, [1, 'bad', 3]))
    dict_s = Serializer(list[int])
    with pytest.raises(SchemaValidationError) as d:
        dict_s.load([1, 'bad', 3])
    assert [(x.message, x.instance_path) for x in e.value.errors] == [
        (x.message, x.instance_path) for x in d.value.errors
    ]


@parametrize_codec
def test_entity_unknown_keys_skipped(codec):
    s = Serializer(Inner, codec=codec)
    raw = dump_any(codec, {'name': 'x', 'unknown': {'deep': [1]}, 'score': 1.0})
    assert s.load(raw) == Inner(name='x', score=1.0)


@parametrize_codec
def test_entity_missing_required_error_parity(codec):
    s = Serializer(Inner)
    sc = Serializer(Inner, codec=codec)
    bad = {'name': 'x'}
    with pytest.raises(SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(SchemaValidationError) as c:
        sc.load(dump_any(codec, bad))
    assert [(e.message, e.instance_path) for e in c.value.errors] == [
        (e.message, e.instance_path) for e in d.value.errors
    ]


@parametrize_codec
def test_entity_field_error_path_parity(codec):
    s = Serializer(Everything)
    sc = Serializer(Everything, codec=codec)
    bad = s.dump(EVERYTHING)
    bad['nested'] = {'name': 'x', 'score': 'notfloat'}
    with pytest.raises(SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(SchemaValidationError) as c:
        sc.load(dump_any(codec, bad))
    assert [(e.message, e.instance_path) for e in c.value.errors] == [
        (e.message, e.instance_path) for e in d.value.errors
    ]


@parametrize_codec
def test_entity_defaults_applied(codec):
    s = Serializer(Everything, codec=codec)
    payload = Serializer(Everything).dump(EVERYTHING)
    del payload['with_default']  # has default=5
    del payload['items']  # has default_factory=list
    obj = s.load(dump_any(codec, payload))
    assert obj.with_default == 5
    assert obj.items == []


@parametrize_codec
def test_camelcase_codec(codec):
    @dataclass
    class TwoWords:
        long_name: str

    s = Serializer(TwoWords, camelcase_fields=True, codec=codec)
    assert load_any(codec, s.dump(TwoWords(long_name='a'))) == {'longName': 'a'}
    assert s.load(dump_any(codec, {'longName': 'a'})) == TwoWords(long_name='a')


@parametrize_codec
def test_omit_none_codec(codec):
    @dataclass
    class WithOpt:
        a: Optional[int] = None
        b: int = 1

    s = Serializer(WithOpt, omit_none=True, codec=codec)
    assert load_any(codec, s.dump(WithOpt())) == {'b': 1}


@parametrize_codec
def test_typeddict_codec_roundtrip(codec):
    class Movie(TypedDict):
        name: str
        year: int

    s = Serializer(Movie, codec=codec)
    val: Movie = {'name': 'Blade Runner', 'year': 1982}
    assert load_any(codec, s.dump(val)) == {'name': 'Blade Runner', 'year': 1982}
    assert s.load(dump_any(codec, val)) == val


@parametrize_codec
def test_typeddict_codec_matches_dict_path(codec):
    class Movie(TypedDict):
        name: str
        year: int

    s = Serializer(Movie)
    sc = Serializer(Movie, codec=codec)
    val: Movie = {'name': 'Blade Runner', 'year': 1982}
    # dump parity
    assert load_any(codec, sc.dump(val)) == s.dump(val)
    # load parity (including unknown-key skipping)
    raw_dict = {'name': 'x', 'year': 1, 'unknown': [1, 2]}
    assert sc.load(dump_any(codec, raw_dict)) == s.load(raw_dict)


@parametrize_codec
def test_typeddict_partial_codec_parity(codec):
    class Movie(TypedDict):
        name: str
        year: NotRequired[int]

    s = Serializer(Movie)
    sc = Serializer(Movie, codec=codec)
    val: Movie = {'name': 'x'}  # optional 'year' omitted
    assert load_any(codec, sc.dump(val)) == s.dump(val)
    assert sc.load(dump_any(codec, val)) == s.load(dict(val))


@parametrize_codec
def test_flatten_parity_codec(codec):
    @dataclass
    class Address:
        street: str
        city: str
        country: str

    @dataclass
    class Person:
        name: str
        age: int
        address: Annotated[Address, Flatten]
        extra: Annotated[dict[str, Any], Flatten]

    person = Person(
        name='John',
        age=30,
        address=Address(street='123 Main', city='NYC', country='USA'),
        extra={'phone': '555-1234'},
    )
    s_dict = Serializer(Person)
    s_codec = Serializer(Person, codec=codec)
    # dump parity: streaming falls back to the bridge for flatten entities
    assert load_any(codec, s_codec.dump(person)) == s_dict.dump(person)
    # load parity: native flatten streaming round-trips exactly like the bridge did
    assert s_codec.load(s_codec.dump(person)) == person
    assert s_codec.load(dump_any(codec, s_dict.dump(person))) == person


@parametrize_codec
def test_flatten_struct_only_parity_codec(codec):
    @dataclass
    class Address:
        street: str
        city: str

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    person = Person(name='John', address=Address(street='123 Main', city='NYC'))
    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    assert load_any(codec, sc.dump(person)) == s.dump(person)
    assert sc.load(sc.dump(person)) == person
    assert sc.load(dump_any(codec, s.dump(person))) == s.load(s.dump(person))


@parametrize_codec
def test_flatten_dict_only_parity_codec(codec):
    @dataclass
    class Person:
        name: str
        extra: Annotated[dict[str, Any], Flatten]

    person = Person(name='John', extra={'phone': '555-1234', 'age': 30})
    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    assert load_any(codec, sc.dump(person)) == s.dump(person)
    assert sc.load(sc.dump(person)) == person
    assert sc.load(dump_any(codec, s.dump(person))) == s.load(s.dump(person))


@parametrize_codec
def test_flatten_nested_parity_codec(codec):
    # A flatten field whose own type itself has a flatten field: the outer stream
    # collects unknowns for `address`, then `Address.load` recurses into `geo` normally.
    @dataclass
    class GeoInfo:
        lat: float
        lon: float

    @dataclass
    class Address:
        street: str
        geo: Annotated[GeoInfo, Flatten]

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    person = Person(name='John', address=Address(street='123 Main', geo=GeoInfo(lat=1.0, lon=2.0)))
    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    assert load_any(codec, sc.dump(person)) == s.dump(person)
    assert sc.load(sc.dump(person)) == person
    assert sc.load(dump_any(codec, s.dump(person))) == s.load(s.dump(person))


@parametrize_codec
def test_flatten_missing_optional_default_parity_codec(codec):
    @dataclass
    class Address:
        street: str
        city: str = 'Unknown'

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    # 'city' is entirely absent from the wire payload; Address.city default applies.
    raw_dict = {'name': 'John', 'street': '123 Main'}
    raw = dump_any(codec, raw_dict)
    assert sc.load(raw) == s.load(raw_dict)
    assert sc.load(raw) == Person(name='John', address=Address(street='123 Main', city='Unknown'))


@parametrize_codec
def test_flatten_extra_unknown_keys_parity_codec(codec):
    @dataclass
    class Address:
        street: str
        city: str

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]
        extra: Annotated[dict[str, Any], Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    raw_dict = {'name': 'John', 'street': '123 Main', 'city': 'NYC', 'phone': '555-1234', 'note': 'vip'}
    raw = dump_any(codec, raw_dict)
    expected = Person(
        name='John',
        address=Address(street='123 Main', city='NYC'),
        extra={'phone': '555-1234', 'note': 'vip'},
    )
    assert sc.load(raw) == expected
    assert sc.load(raw) == s.load(raw_dict)


@parametrize_codec
def test_flatten_nested_dict_catchall_key_overlap_divergence_codec(codec):
    # Pre-existing divergence (not introduced by this PR): the dict path re-passes the
    # entire raw mapping into `Inner.load`, so a key already claimed by `Outer.a` also
    # lands in `Inner`'s catch-all; the streaming path routes each key to one destination
    # only. Pins both current behaviors — not asserting they agree, not a bug to fix here.
    @dataclass
    class Inner:
        x: int
        rest: Annotated[dict[str, Any], Flatten]

    @dataclass
    class Outer:
        a: int
        inner: Annotated[Inner, Flatten]

    s = Serializer(Outer)
    sc = Serializer(Outer, codec=codec)
    raw_dict = {'a': 1, 'x': 2, 'zzz': 3}
    raw = dump_any(codec, raw_dict)
    assert s.load(raw_dict) == Outer(a=1, inner=Inner(x=2, rest={'a': 1, 'zzz': 3}))
    assert sc.load(raw) == Outer(a=1, inner=Inner(x=2, rest={'zzz': 3}))


@parametrize_codec
def test_flatten_struct_only_extra_key_dropped_parity_codec(codec):
    # No dict-flatten catch-all here, so an unrecognized key is silently dropped (same as the dict path).
    @dataclass
    class Address:
        street: str
        city: str

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    raw_dict = {'name': 'John', 'street': '123 Main', 'city': 'NYC', 'unexpected': 123}
    raw = dump_any(codec, raw_dict)
    assert sc.load(raw) == s.load(raw_dict)
    assert sc.load(raw) == Person(name='John', address=Address(street='123 Main', city='NYC'))


@parametrize_codec
def test_flatten_field_error_path_parity_codec(codec):
    @dataclass
    class Address:
        street: str
        city: str

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    bad = {'name': 'John', 'street': '123 Main', 'city': 123}
    with pytest.raises(SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(SchemaValidationError) as c:
        sc.load(dump_any(codec, bad))
    assert [(e.message, e.instance_path) for e in c.value.errors] == [
        (e.message, e.instance_path) for e in d.value.errors
    ]


@parametrize_codec
def test_flatten_missing_required_error_parity_codec(codec):
    @dataclass
    class Address:
        street: str
        city: str

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    bad = {'name': 'John', 'street': '123 Main'}  # city missing entirely
    with pytest.raises(SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(SchemaValidationError) as c:
        sc.load(dump_any(codec, bad))
    assert [(e.message, e.instance_path) for e in c.value.errors] == [
        (e.message, e.instance_path) for e in d.value.errors
    ]


@parametrize_codec
def test_flatten_dict_value_error_path_parity_codec(codec):
    @dataclass
    class Person:
        name: str
        extra: Annotated[dict[str, int], Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    bad = {'name': 'John', 'age': 'not-an-int'}
    with pytest.raises(SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(SchemaValidationError) as c:
        sc.load(dump_any(codec, bad))
    assert [(e.message, e.instance_path) for e in c.value.errors] == [
        (e.message, e.instance_path) for e in d.value.errors
    ]


@parametrize_codec
def test_flatten_wrong_type_error_parity_codec(codec):
    @dataclass
    class Address:
        street: str

    @dataclass
    class Person:
        name: str
        address: Annotated[Address, Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    with pytest.raises(SchemaValidationError) as d:
        s.load([1, 2, 3])
    with pytest.raises(SchemaValidationError) as c:
        sc.load(dump_any(codec, [1, 2, 3]))
    # Only instance_path is compared: the message embeds the raw wire form on the
    # codec path vs a Python repr() on the dict path.
    assert [e.instance_path for e in c.value.errors] == [e.instance_path for e in d.value.errors]
    assert 'not of type "object"' in c.value.errors[0].message
    assert 'not of type "object"' in d.value.errors[0].message


@parametrize_codec
def test_typeddict_flatten_struct_only_parity_codec(codec):
    class Address(TypedDict):
        street: str
        city: str

    class Person(TypedDict):
        name: str
        address: Annotated[Address, Flatten]

    person: Person = {'name': 'John', 'address': {'street': '123 Main', 'city': 'NYC'}}
    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    assert load_any(codec, sc.dump(person)) == s.dump(person)
    assert sc.load(sc.dump(person)) == person
    assert sc.load(dump_any(codec, s.dump(person))) == s.load(s.dump(person))


@parametrize_codec
def test_typeddict_flatten_dict_only_parity_codec(codec):
    class Person(TypedDict):
        name: str
        extra: Annotated[dict[str, Any], Flatten]

    person: Person = {'name': 'John', 'extra': {'phone': '555-1234', 'age': 30}}
    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    assert load_any(codec, sc.dump(person)) == s.dump(person)
    assert sc.load(sc.dump(person)) == person
    assert sc.load(dump_any(codec, s.dump(person))) == s.load(s.dump(person))


@parametrize_codec
def test_typeddict_flatten_struct_and_dict_parity_codec(codec):
    class Address(TypedDict):
        street: str
        city: str
        country: str

    class Person(TypedDict):
        name: str
        age: int
        address: Annotated[Address, Flatten]
        extra: Annotated[dict[str, Any], Flatten]

    person: Person = {
        'name': 'John',
        'age': 30,
        'address': {'street': '123 Main', 'city': 'NYC', 'country': 'USA'},
        'extra': {'phone': '555-1234'},
    }
    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    assert load_any(codec, sc.dump(person)) == s.dump(person)
    assert sc.load(sc.dump(person)) == person
    assert sc.load(dump_any(codec, s.dump(person))) == s.load(s.dump(person))


@parametrize_codec_or_dict
def test_typeddict_missing_optional_key(codec):
    class Movie(TypedDict):
        title: str
        year: NotRequired[int]

    serializer = Serializer(Movie, codec=codec)
    raw = {'title': 'x'}
    loaded = serializer.load(raw if codec is None else dump_any(codec, raw))
    assert loaded == {'title': 'x'}
    assert as_python(codec, serializer.dump(loaded)) == raw


@parametrize_codec_or_dict
def test_typeddict_missing_key_with_forced_default(codec):
    class Movie(TypedDict):
        year: int | None
        month: NotRequired[int | None]

    serializer = Serializer(Movie, codec=codec, force_default_for_optional=True)
    for raw, expected in (({}, {'year': None}), ({'month': None}, {'year': None, 'month': None})):
        assert serializer.load(raw if codec is None else dump_any(codec, raw)) == expected


@parametrize_codec
def test_typeddict_flatten_missing_optional_key_codec(codec):
    class Address(TypedDict):
        street: str
        city: NotRequired[str]

    class Person(TypedDict):
        name: str
        age: NotRequired[int]
        address: Annotated[Address, Flatten]

    s = Serializer(Person)
    sc = Serializer(Person, codec=codec)
    raw_dict = {'name': 'John', 'street': '123 Main'}
    raw = dump_any(codec, raw_dict)
    assert sc.load(raw) == s.load(raw_dict)
    assert sc.load(raw) == {'name': 'John', 'address': {'street': '123 Main'}}


@parametrize_codec
def test_union_codec(codec):
    @dataclass
    class P:
        name: str
        score: float

    s = Serializer(int | str | P, codec=codec)
    # primitive members: streaming materializes via parse_any and reuses the load loop
    assert s.load(dump_any(codec, 5)) == 5
    assert s.load(dump_any(codec, 'x')) == 'x'
    # container member: raw span is captured and re-parsed by the matching variant
    assert s.load(dump_any(codec, {'name': 'n', 'score': 1.0})) == P(name='n', score=1.0)
    # discriminator-free container with extra keys still round-trips to the entity
    assert s.load(dump_any(codec, {'score': 2.5, 'name': 'z'})) == P(name='z', score=2.5)
    # round-trip of primitive members (dataclass dump inside an untagged union returns the
    # object unchanged on the dict path, so it's not serializable via a byte codec here)
    assert s.load(s.dump(5)) == 5
    assert s.load(s.dump('x')) == 'x'


@parametrize_codec
def test_union_all_fail_parity(codec):
    def type_suffix(msg):
        # Only the "is not of type <name>" suffix is comparable across paths: the value
        # repr differs (raw wire bytes vs Python repr()), and a second Serializer for the
        # same type gets a disambiguation counter ("int | str1"); strip both.
        return re.sub(r'\d*"$', '"', msg.split('is not of type', 1)[-1])

    s = Serializer(int | str)
    sc = Serializer(int | str, codec=codec)
    bad = [1, 2, 3]  # neither int nor str -> drives the container all-fail branch
    with pytest.raises(serpyco_rs.SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(serpyco_rs.SchemaValidationError) as c:
        sc.load(dump_any(codec, bad))
    assert [e.instance_path for e in c.value.errors] == [e.instance_path for e in d.value.errors]
    assert [type_suffix(e.message) for e in c.value.errors] == [type_suffix(e.message) for e in d.value.errors]


@parametrize_codec
def test_discriminated_union_codec(codec):
    @dataclass
    class Cat:
        kind: Literal['cat']
        meow: str

    @dataclass
    class Dog:
        kind: Literal['dog']
        bark: str

    Pet = Annotated[Union[Cat, Dog], Discriminator('kind')]
    s = Serializer(Pet, codec=codec)
    # discriminator NOT first key -> requires scan-ahead
    assert s.load(dump_any(codec, {'meow': 'm', 'kind': 'cat'})) == Cat(kind='cat', meow='m')
    assert s.load(s.dump(Dog(kind='dog', bark='woof'))) == Dog(kind='dog', bark='woof')

    # unknown tag + missing discriminator: parity with the dict-path
    sd = Serializer(Pet)
    for bad in ({'kind': 'fish', 'meow': 'm'}, {'meow': 'm'}):
        with pytest.raises(serpyco_rs.SchemaValidationError) as d:
            sd.load(bad)
        with pytest.raises(serpyco_rs.SchemaValidationError) as c:
            s.load(dump_any(codec, bad))
        assert [(e.message, e.instance_path) for e in c.value.errors] == [
            (e.message, e.instance_path) for e in d.value.errors
        ]


@parametrize_codec
def test_untagged_union_dump_entity(codec):
    @dataclass
    class P:
        name: str
        score: float

    # entity is the SECOND member, after a scalar whose dump doesn't validate
    s = Serializer(int | P, codec=codec)
    data = s.dump(P(name='n', score=1.5))
    assert load_any(codec, data) == {'name': 'n', 'score': 1.5}
    assert s.load(data) == P(name='n', score=1.5)
    assert load_any(codec, s.dump(7)) == 7
    assert s.load(s.dump(7)) == 7


@parametrize_codec
def test_untagged_union_dump_roundtrip_both_orders(codec):
    @dataclass
    class A:
        a: int

    @dataclass
    class B:
        b: str

    s = Serializer(A | B, codec=codec)
    assert s.load(s.dump(A(a=1))) == A(a=1)
    assert s.load(s.dump(B(b='x'))) == B(b='x')


# --- parity sweeps: dumped/round-tripped through PARITY_CASES/ROUNDTRIP_ONLY_CASES above ---


@parametrize_codec
@pytest.mark.parametrize(('typ', 'value'), PARITY_CASES)
def test_parity_dump(typ, value, codec):
    s = Serializer(typ)
    sc = Serializer(typ, codec=codec)
    assert load_any(codec, sc.dump(value)) == s.dump(value)


@parametrize_codec
@pytest.mark.parametrize(('typ', 'value'), PARITY_CASES)
def test_parity_roundtrip(typ, value, codec):
    sc = Serializer(typ, codec=codec)
    assert sc.load(sc.dump(value)) == value


@parametrize_codec
@pytest.mark.parametrize(('typ', 'value'), ROUNDTRIP_ONLY_CASES)
def test_parity_roundtrip_only(typ, value, codec):
    sc = Serializer(typ, codec=codec)
    assert sc.load(sc.dump(value)) == value


@parametrize_codec
def test_custom_type_resolver_parity(codec):
    # custom_type_resolver is a Serializer kwarg the parametrized PARITY_CASES signature
    # can't supply, so this case is checked directly instead of joining that sweep.
    class IPv4Type(CustomType[IPv4Address, str]):
        def serialize(self, value: IPv4Address) -> str:
            return str(value)

        def deserialize(self, value: str) -> IPv4Address:
            return IPv4Address(value)

        def get_json_schema(self):
            return {'type': 'string', 'format': 'ipv4'}

    def resolver(t: type):
        return IPv4Type() if t is IPv4Address else None

    @dataclass
    class Data:
        ip: IPv4Address

    val = Data(ip=IPv4Address('1.1.1.1'))
    s = Serializer(Data, custom_type_resolver=resolver)
    sc = Serializer(Data, custom_type_resolver=resolver, codec=codec)
    assert load_any(codec, sc.dump(val)) == s.dump(val)
    assert sc.load(sc.dump(val)) == val


@parametrize_codec
@pytest.mark.parametrize(('typ', 'bad'), ERROR_PARITY_CASES)
def test_error_parity(typ, bad, codec):
    s = Serializer(typ)
    sc = Serializer(typ, codec=codec)
    with pytest.raises(SchemaValidationError) as dict_err:
        s.load(bad)
    with pytest.raises(SchemaValidationError) as codec_err:
        sc.load(dump_any(codec, bad))
    assert [(e.message, e.instance_path) for e in codec_err.value.errors] == [
        (e.message, e.instance_path) for e in dict_err.value.errors
    ]


@parametrize_codec
def test_load_rejects_unsupported_input_type(codec):
    # Wrong argument type is TypeError, not RuntimeError, so callers can `except TypeError`.
    s = Serializer(int, codec=codec)
    for bad in (123, None, {'a': 1}, [1]):
        with pytest.raises(TypeError):
            s.load(bad)


@parametrize_codec
def test_bound_codec_cannot_be_disabled_per_call(codec):
    # A per-call codec selects a format; it does not switch the dict path back on —
    # `codec=None` is indistinguishable from "omitted". Keeping both modes means NOT
    # binding a codec and passing it per call instead (checked below).
    @dataclass
    class M:
        a: int

    bound = Serializer(M, codec=codec)
    disabled = bound.dump(M(a=1), codec=None)
    assert isinstance(disabled, bytes)  # codec=None did not fall back to the dict path
    assert bound.load(disabled, codec=None) == M(a=1)

    # documented way to keep both modes on one serializer
    unbound = Serializer(M)
    assert unbound.dump(M(a=1)) == {'a': 1}
    per_call = unbound.dump(M(a=1), codec=codec)
    assert isinstance(per_call, bytes)
    assert unbound.load({'a': 1}) == M(a=1)
    assert unbound.load(per_call, codec=codec) == M(a=1)


@parametrize_codec
def test_codec_entity_dump_attribute_error_is_chained(codec):
    # Same as the dict path: a broken property isn't reinterpreted as "wrong shape" —
    # the original AttributeError stays reachable as __cause__.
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

    s = Serializer(Bar, codec=codec)
    with pytest.raises(serpyco_rs.SchemaValidationError) as e:
        s.dump(BadBar())

    assert isinstance(e.value.__cause__, AttributeError)
    assert 'internal bug in my property' in str(e.value.__cause__)


@parametrize_codec
def test_codec_int_dump_accepts_int_subclass(codec):
    # An `int` subclass (IntEnum/IntFlag) must dump like the dict path; only `bool` stays
    # rejected. Mirrors StringEncoder already accepting `str` subclasses (StrEnum).
    class Level(IntEnum):
        LOW = 1

    s = Serializer(int, codec=codec)
    assert s.load(s.dump(Level.LOW)) == 1
    with pytest.raises(serpyco_rs.SchemaValidationError):
        s.dump(True)


@parametrize_codec
def test_codec_float_dump_accepts_int_subclass(codec):
    class Level(IntEnum):
        LOW = 1

    s = Serializer(float, codec=codec)
    assert s.load(s.dump(Level.LOW)) == 1


@parametrize_codec
def test_codec_str_dump_accepts_str_subclass(codec):
    # The reference behaviour the int side is being aligned with.
    class Name(str):
        pass

    s = Serializer(str, codec=codec)
    assert s.load(s.dump(Name('x'))) == 'x'


@parametrize_codec
def test_codec_bytes_union_dump_skips_to_next_member(codec):
    # `bytes` before a serializable member must not abort union probing.
    s = Serializer(Union[bytes, str], codec=codec)
    assert isinstance(s.dump('x'), bytes)
    assert s.load(s.dump('x')) == 'x'
    if codec is MSGPACK:
        assert s.load(s.dump(b'x')) == b'x'
    else:
        # JSON has no binary value, so no member can serialize genuine bytes.
        with pytest.raises(serpyco_rs.ValidationError):
            s.dump(b'x')


@parametrize_codec
def test_codec_dict_omit_none_validates_key(codec):
    # under omit_none, a skipped None value must not mask key validation.
    s = Serializer(dict[Color, Optional[int]], codec=codec, omit_none=True)
    sd = Serializer(dict[Color, Optional[int]], omit_none=True)
    bad = {'not_a_color': None}
    with pytest.raises(serpyco_rs.SchemaValidationError):
        sd.dump(bad)
    with pytest.raises(serpyco_rs.SchemaValidationError):
        s.dump(bad)  # codec must too (currently returns an empty object)
    assert s.load(s.dump({Color.RED: None})) == {}
    assert load_any(codec, s.dump({Color.RED: 5})) == {'red': 5}


@parametrize_codec
def test_union_kind_narrowing_reads_off_the_cursor(codec):
    # A union whose members occupy distinct wire kinds is resolved by kind alone: the
    # sole viable member reads straight off the cursor (no skip pass, no re-parse).
    @dataclass
    class P:
        name: str
        score: float

    s = Serializer(Union[P, str], codec=codec)
    assert s.load(dump_any(codec, {'name': 'n', 'score': 1.5})) == P(name='n', score=1.5)
    assert s.load(dump_any(codec, 'plain')) == 'plain'

    # Ambiguous kinds (both members accept a number) keep the probing path.
    si = Serializer(Union[int, float], codec=codec)
    assert si.load(dump_any(codec, 7)) == 7
    assert si.load(dump_any(codec, 1.5)) == 1.5


@parametrize_codec
def test_union_kind_narrowing_error_is_the_member_error(codec):
    # With one viable member, its error surfaces as-is (path points at the field, not
    # the union root) — deliberate divergence from the dict path's root-level report.
    @dataclass
    class P:
        foo: int

    sc = Serializer(Union[int, P], codec=codec)
    with pytest.raises(serpyco_rs.SchemaValidationError) as c:
        sc.load(dump_any(codec, {'foo': 'not-an-int'}))
    (err,) = c.value.errors
    assert err.instance_path == 'foo'
    assert 'is not of type "integer"' in err.message

    # No member accepts the kind -> the union's own error at the root.
    with pytest.raises(serpyco_rs.SchemaValidationError) as c:
        sc.load(dump_any(codec, [1]))
    (err,) = c.value.errors
    assert err.instance_path == ''
    assert 'is not of type' in err.message


@parametrize_codec
def test_union_kind_narrowing_keeps_optional_and_nested_members(codec):
    # Optional accepts null on top of whatever it wraps, so `None` stays viable
    # next to a same-kind member instead of being narrowed away.
    @dataclass
    class P:
        foo: int

    s = Serializer(Union[Optional[P], str], codec=codec)
    assert s.load(dump_any(codec, None)) is None
    assert s.load(dump_any(codec, {'foo': 1})) == P(foo=1)
    assert s.load(dump_any(codec, 's')) == 's'


@parametrize_codec
def test_entity_load_key_order_independent(codec):
    # The streaming load path guesses keys arrive in schema order; a shuffled or
    # unknown-key-interleaved document must load identically (duplicate-key case:
    # test_entity_load_duplicate_key_last_wins, needs raw JSON, not a dict).
    @dataclass
    class M:
        a: int
        b: str
        c: bool
        d: Optional[int] = None

    s = Serializer(M, codec=codec)
    sd = Serializer(M)
    for raw_dict in (
        {'a': 1, 'b': 'x', 'c': True, 'd': 2},  # schema order
        {'d': 2, 'c': True, 'b': 'x', 'a': 1},  # reversed
        {'b': 'x', 'a': 1, 'd': 2, 'c': True},  # shuffled
        {'a': 1, 'zzz': [1, {'k': 2}], 'b': 'x', 'c': True, 'd': 2},  # unknown key between
    ):
        assert s.load(dump_any(codec, raw_dict)) == sd.load(raw_dict) == M(a=1, b='x', c=True, d=2)

    # missing trailing field falls back to its default
    raw = dump_any(codec, {'a': 1, 'b': 'x', 'c': False})
    assert s.load(raw) == M(a=1, b='x', c=False, d=None)


# ==============================================================================
# JSON-specific tests: raw byte literals, malformed-input recovery, string-escape
# decoding, exact dump bytes — none of it generalizes, so it's hardcoded to JSON
# rather than forced through the dump_any/load_any helpers above.
# ==============================================================================


@pytest.mark.parametrize(('typ', 'value'), PARITY_CASES)
def test_parity_dump_json_oracle(typ, value):
    # test_parity_dump decodes both sides via `load_any`, which shares low-level
    # Parser/Writer primitives with the encoders under test — a self-consistency
    # check, not independent (a shared string-escaping/float-formatting bug would
    # slip through). Re-run with `json.loads`, CPython's independent JSON parser,
    # as a real oracle for the same matrix.
    s = Serializer(typ)
    sc = Serializer(typ, codec=JSON)
    assert json.loads(sc.dump(value)) == s.dump(value)


class _StrSubclass(str):
    pass


@pytest.mark.parametrize('fill', ['a', 'é', 'ж', '漢', '😀'])
@pytest.mark.parametrize('special', ['"', '\\', '\x00', '\n', '\x1f', '\x7f', ' '])
def test_json_str_dump_escapes_at_every_position(fill, special):
    texts = [fill * n + special + fill * m for n in range(18) for m in range(18)]
    texts += [fill * n for n in range(34)]
    data = {text: [text, _StrSubclass(text)] for text in texts}
    expected = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
    for typ in (dict[str, list[str]], Any):
        assert Serializer(typ, codec=JSON).dump(data) == expected


@pytest.mark.parametrize('name', ['', 'a"', 'abcdefgh', 'abcdefgh"\x00', 'abcdefghijk\\ж\n'])
def test_json_field_name_is_escaped(name):
    @dataclass
    class Model:
        x: Annotated[int, Alias(name)]

    expected = json.dumps({name: 1}, ensure_ascii=False, separators=(',', ':')).encode()
    assert Serializer(Model, codec=JSON).dump(Model(1)) == expected


@parametrize_codec
def test_rendered_names_and_members_of_any_length(codec):
    # They are copied in one 32-byte block plus the rest.
    for n in range(70):
        name = 'k' * n

        @dataclass
        class Model:
            x: Annotated[Literal[name], Alias(name)]
            y: int = 5

        assert load_any(codec, Serializer(Model, codec=codec).dump(Model(name))) == {name: name, 'y': 5}


@dataclass
class _JsonSkipping:
    y: int = 0


@dataclass
class _JsonUnionStr:
    x: str


@pytest.mark.parametrize('skipped', [b'"\xff"', b'["\xff"]', b'{"\xff": 1}'])
def test_json_skipped_value_is_not_validated(skipped):
    # jiter skips strings structurally; the msgpack codec follows the same policy.
    raw = b'{"x": ' + skipped + b', "y": 5}'
    assert Serializer(_JsonSkipping, codec=JSON).load(raw) == _JsonSkipping(y=5)


def test_json_known_str_field_rejects_invalid_utf8():
    with pytest.raises(serpyco_rs.DecodeError):
        Serializer(_JsonUnionStr, codec=JSON).load(b'{"x": "\xff"}')


@pytest.mark.parametrize('pad', [1, 2042, 2043, 5000])
def test_json_union_result_does_not_depend_on_length(pad):
    raw = b'{"x": ["' + b'x' * pad + b'", "\xff"]}'
    assert Serializer(_JsonUnionStr | _JsonSkipping, codec=JSON).load(raw) == _JsonSkipping()


def test_json_schema_error_renders_invalid_utf8():
    with pytest.raises(SchemaValidationError) as exc:
        Serializer(int, codec=JSON).load(b'"a\xffb"')
    assert '"a\ufffdb"' in str(exc.value)


def test_malformed_json_raises_decode_error():
    s = Serializer(Inner, codec=JSON)
    for bad in (b'{', b'', b'{"name": "x", "score": }', b'[1,]'):
        with pytest.raises(serpyco_rs.DecodeError):
            s.load(bad)


def test_nan_raises():
    # NaN/Infinity have no representation in JSON's grammar; a future binary codec's
    # float type could legitimately accept them (IEEE-754 doubles do) — JSON-specific, not general.
    s = Serializer(float, codec=JSON)
    with pytest.raises(ValidationError):
        s.dump(float('nan'))


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (0.0, b'0.0'),
        (-0.0, b'-0.0'),
        (1.0, b'1.0'),
        (-2.0, b'-2.0'),
        (0.1, b'0.1'),
        (3.14, b'3.14'),
        (123456789.0, b'123456789.0'),
        (1e15, b'1000000000000000.0'),
        (9999999999999998.0, b'9999999999999998.0'),
        (1e16, b'1e+16'),
        (-1e16, b'-1e+16'),
        (1e22, b'1e+22'),
        (1.5e300, b'1.5e+300'),
        (1.7976931348623157e308, b'1.7976931348623157e+308'),
        (1e-5, b'0.00001'),
        (1e-6, b'1e-6'),
        (2.5e-8, b'2.5e-8'),
        (5e-324, b'5e-324'),
        (2.2250738585072014e-308, b'2.2250738585072014e-308'),
    ],
)
@pytest.mark.parametrize('typ', [float, Any])
def test_float_dump_bytes_json(typ, value, expected):
    # Positive exponents render as `1e+16`, matching stdlib json and orjson.
    assert Serializer(typ, codec=JSON).dump(value) == expected


NUMBER_TOKENS = [
    '0',
    '-0',
    '-0.0',
    '1.5',
    '0.5',
    '-0.5',
    '4503599627370495.5',
    '4503599627370496.5',
    '1E5',
    '1e+0',
    '1E-2',
    '2e3',
    '1e400',
    '-1e400',
    '5e-324',
    '1e-400',
    '-1e-400',
    '9007199254740991',
    '-9007199254740991',
    '9007199254740992',
    '-9007199254740992',
    '9007199254740993',
    '-9007199254740993',
    '9223372036854775807',
    '9223372036854775808',
    '-9223372036854775808',
    '-9223372036854775809',
    '1234567',
    '12345678',
    '123456789',
    '1234567.5',
    '12345678.5',
    '-12345678e2',
    '123456789E-3',
    '123456789012345678901234567890',
    '1234567890123456789.5',
    '0.1234567890123456789012345',
    '3.141592653589793238462643383279',
]


@pytest.mark.parametrize('typ', [float, Any])
@pytest.mark.parametrize('token', NUMBER_TOKENS)
def test_number_load_matches_stdlib_json(typ, token):
    # Integer-shaped tokens stay int (also on a float field); everything else is a float.
    expected = json.loads(token)
    loaded = Serializer(typ, codec=JSON).load(token.encode())
    assert type(loaded) is type(expected)
    assert repr(loaded) == repr(expected)


@pytest.mark.parametrize(
    'raw',
    ['[1,2.5]', '[-1,2e3]', '[2.5,1]', '[1.25,-0,7]', '[ 1 , 2.0 ,3.5 ]', '[12345678,1234567.5,-1234567e1,7]'],
)
def test_number_list_load_matches_stdlib_json(raw):
    expected = json.loads(raw)
    loaded = Serializer(list[float], codec=JSON).load(raw.encode())
    assert [(type(v), repr(v)) for v in loaded] == [(type(v), repr(v)) for v in expected]


@pytest.mark.parametrize(
    ('token', 'error_pos'),
    [
        ('1' * 4300 + '.5', None),
        ('1' * 4301 + '.5', 4301),
        ('-' + '1' * 4300 + 'e1', None),
        ('-' + '1' * 4301 + 'e1', 4302),
        ('1' * 4300, None),
        ('1' * 4301, 4301),
    ],
)
def test_float_load_integer_part_length_limit(token, error_pos):
    # Same 4300-digit integer-part cap as jiter's int and range scans, including before a `.`/exponent.
    s = Serializer(float, codec=JSON)
    if error_pos is None:
        assert s.load(token.encode()) == json.loads(token)
    else:
        with pytest.raises(serpyco_rs.DecodeError, match=f'position {error_pos}'):
            s.load(token.encode())


@pytest.mark.parametrize(
    'token',
    [
        '1' + '0' * 4300 + 'e-4300',
        '1' * 4301 + 'e-4300',
        '1' * 4301 + 'e-5000',
        '-' + '1' * 4300 + 'e-4300',
        '-' + '1' * 4301 + 'e-4300',
        '0.' + '0' * 5000 + '1',
        '1e' + '0' * 5000,
        '1' + '0' * 4300 + 'e-4301',
        '-' + '1' * 4300 + '.5e-9999',
        '1' * 4300 + '.' + '1' * 5000,
        '-' + '1' * 4299 + 'e1',
    ],
)
def test_float_load_integer_part_limit_matches_any(token):
    # A negative exponent can bring an over-long integer part back into range; the cap must still apply.
    raw = b'[ 7, \t' + token.encode() + b']'

    def outcome(typ):
        try:
            return Serializer(typ, codec=JSON).load(raw)
        except serpyco_rs.DecodeError as e:
            return str(e)

    assert outcome(list[float]) == outcome(list[Any])


@pytest.mark.parametrize(
    'token',
    [
        '01',
        '-01',
        '00',
        '1.',
        '1.e5',
        '1e',
        '1e+',
        '-',
        '-x',
        '-.5',
        '-Infinity',
        'Infinity',
        'NaN',
        '1.5.2',
        '1e2e3',
        '0x1',
    ],
)
def test_float_load_malformed_number_matches_any(token):
    raw = b'[ 7, ' + token.encode() + b']'

    def outcome(typ):
        try:
            return Serializer(typ, codec=JSON).load(raw)
        except serpyco_rs.DecodeError as e:
            return str(e)

    assert outcome(list[float]) == outcome(list[Any])


def test_scalar_edges_json_specific():
    # Pieces of scalar-edges that are inherently about JSON's textual grammar and
    # cannot be phrased through another format's wire form.
    s_str = Serializer(str, codec=JSON)
    # \n and \u0000 are JSON string-escape syntax; a binary codec's strings are raw
    # UTF-8 with no such escape grammar to decode.
    assert s_str.load('"a\\nb\\u0000"'.encode()) == 'a\nb\x00'

    s_dec = Serializer(Decimal, codec=JSON)
    # Unquoted JSON number token: precision comes from raw source text, not a lossy
    # float64 round-trip. A binary codec has no raw text to preserve for a number.
    assert s_dec.load(b'1.1') == Decimal('1.1')


CYRILLIC = 'квартира светлая просторная, ремонт; вид на парк'
NON_ASCII_STRINGS = [
    'é',
    'ÿ',  # U+00FF: the widest char of a 1-byte str
    'Ā',  # U+0100: the narrowest char of a 2-byte str
    '\uffff',
    '\U00010000',
    'ж',
    'Ж — «ёлка» € 1',  # 1-, 2- and 3-byte sequences in a 2-byte str
    'café crème ÿ' * 8,
    'ascii, é, ж and 😀',
    CYRILLIC,
    CYRILLIC * 4,  # several SIMD chunks
    'a' * 70 + 'ж',
    'ж' + 'a' * 70,
    # Char counting sums per 128-byte block: a char split across, and a block of only ASCII.
    'a' * 127 + 'ж',
    'a' + 'ж' * 64,
    'a' * 128 + 'ж\x00é',
    'ж' * 64 + '😀',
]


@parametrize_codec
@pytest.mark.parametrize('value', NON_ASCII_STRINGS)
def test_non_ascii_str_load(codec, value):
    # `==` also checks the str kind: CPython compares kinds before data, so a str
    # built wider than its widest char would not equal the literal.
    for typ, wire in [(str, value), (list[str], [value]), (Any, [value]), (dict[str, str], {value: value})]:
        loaded = Serializer(typ, codec=codec).load(dump_any(codec, wire))
        assert loaded == wire
    loaded = Serializer(str, codec=codec).load(dump_any(codec, value))
    assert loaded.isascii() is False
    assert hash(loaded) == hash(value)


@pytest.mark.parametrize(
    'raw',
    [
        r'"\u0436"',
        r'"\u00e9 and \u00ff"',
        r'"\u0100"',
        r'"\ud83d\ude00"',
        r'"\uD83D\uDE00 upper-case hex"',
        r'"\"q\" \\ \/ \b\f\n\r\t"',
        r'"\n"',
        r'"\\"',
        r'"\u0041\u0042"',  # escapes that decode to ASCII
        r'"\u0000"',
        r'"Привет\nмир"',
        r'"ascii ж é 😀 \u0436 \ud83d\ude00"',
        r'"\nквартира светлая просторная ремонт вид на парк метро рядом\t"',
        '"' + 'квартира светлая просторная, ремонт\\n' * 4 + '"',
        '"' + 'x' * 70 + '\\u0436"',
    ],
)
def test_json_str_load_escapes(raw):
    expected = json.loads(raw)
    data = raw.encode()
    assert Serializer(str, codec=JSON).load(data) == expected
    assert Serializer(list[str], codec=JSON).load(b'[' + data + b',' + data + b']') == [expected, expected]
    assert Serializer(Any, codec=JSON).load(b'[' + data + b']') == [expected]
    assert Serializer(str, codec=JSON).load(data).isascii() is expected.isascii()


@pytest.mark.parametrize(
    ('raw', 'position'),
    [
        (b'["ab\xffc"]', 4),
        (b'["\xd0"]', 2),
        (b'["\\n\xd0\xb6\xd0"]', 6),
        (b'["\xd0\\n"]', 2),
        (b'["' + 'ж'.encode() * 40 + b'\xff"]', 82),
    ],
)
def test_json_str_load_invalid_utf8(raw, position):
    for typ in (list[str], Any):
        with pytest.raises(serpyco_rs.DecodeError, match='invalid unicode code point') as e:
            Serializer(typ, codec=JSON).load(raw)
        assert e.value.position == position


@pytest.mark.parametrize('raw', [rb'"\ud83d"', rb'"\ude00"', rb'"\ud83d x"', rb'"\ud83d\u0041"'])
def test_json_str_load_rejects_lone_surrogates(raw):
    for typ in (str, Any):
        with pytest.raises(serpyco_rs.DecodeError):
            Serializer(typ, codec=JSON).load(raw)


def test_recursion_depth_codec():
    # Bytes are crafted directly, not via dump: dump enforces the same recursion guard
    # being tested here, so going through it first would fail before load is reached.
    s = Serializer(Any, codec=JSON)
    deep = b'[' * 2000 + b'1' + b']' * 2000
    with pytest.raises(RecursionError):
        s.load(deep)


@dataclass
class TreeLeaf:
    kind: Literal['leaf'] = 'leaf'


@dataclass
class TreeNode:
    kind: Literal['node']
    child: Annotated[Union['TreeNode', TreeLeaf], Discriminator('kind')]


@parametrize_codec
def test_nested_discriminated_union_depth(codec):
    # The variant is loaded in place: cutting each object out first hit the JSON parser's own limit near 100 levels.
    s = Serializer(TreeNode, codec=codec)
    tree = TreeLeaf()
    for _ in range(300):
        tree = TreeNode(kind='node', child=tree)

    data = s.dump(tree)
    assert s.dump(s.load(data)) == data

    raw = {'kind': 'leaf'}
    for _ in range(900):
        raw = {'kind': 'node', 'child': raw}
    with pytest.raises(RecursionError):
        Serializer(TreeNode, codec=codec, max_recursion_depth=500).load(dump_any(codec, raw))


@pytest.mark.parametrize(
    'raw',
    [
        b'{"kind": "node", "child": {"kind": "leaf" !}}',  # inside a selected variant
        b'{"kind": "node", "child": {"kind": "oak", "x": !}}',  # after an unknown tag
        b'{"kind": "node", "child": {"kind": 1, "x": !}}',  # after a tag of a wrong type
        b'{"kind": "node", "child": {"x": 1 !}}',  # before any tag
    ],
)
def test_nested_discriminated_union_syntax_error_position(raw):
    with pytest.raises(serpyco_rs.DecodeError) as e:
        Serializer(TreeNode, codec=JSON).load(raw)
    assert e.value.position == raw.index(b'!')


@pytest.mark.parametrize(
    ['codec', 'raw', 'position'],
    [
        (JSON, b'{"kind": "node", "child": {"kind": "\xff"}}', 36),
        (JSON, b'{"kind": "node", "child": {"\xff": 1, "kind": "leaf"}}', 28),
        (JSON, b'{"kind": "node", "child": {"x": "\xff"}}', 33),
        (MSGPACK, b'\x82\xa4kind\xa4node\xa5child\x81\xa4kind\xd4\x01\x02', 23),
    ],
)
def test_nested_discriminated_union_invalid_value_position(codec, raw, position):
    # Skipping a value accepts these; only reading it fails.
    with pytest.raises(serpyco_rs.DecodeError) as e:
        Serializer(TreeNode, codec=codec).load(raw)
    assert e.value.position == position


@pytest.mark.parametrize('t', [TreeNode, Annotated[Union[TreeNode, TreeLeaf], Discriminator('kind')]])
def test_first_error_wins(t):
    # A tagged variant reports a wrong field ahead of a syntax error behind it, as any entity does.
    with pytest.raises(serpyco_rs.SchemaValidationError) as e:
        Serializer(t, codec=JSON).load(b'{"kind": "node", "child": 1, "x": !}')
    assert [error.instance_path for error in e.value.errors] == ['child']


def test_load_json_accepts_str():
    # `load` also accepts `str` (UTF-8 bytes reinterpreted as the wire buffer) — only
    # meaningful for a text format; a binary codec's bytes wouldn't decode as str at all.
    s = Serializer(Inner, codec=JSON)
    raw = s.dump(Inner(name='x', score=1.0))
    assert s.load(raw.decode()) == Inner(name='x', score=1.0)


# IntEncoder::load_format's float branch re-reads the raw token as text and builds the
# error natively (src/format/bridge.rs::wrong_type_err) — no PyFloat materialization. The
# dict path instead renders Python's str() of the parsed float. Both agree for a plain
# decimal (`1.5`, `-0.0`) but diverge whenever JSON's number grammar disagrees with
# Python's float repr (exponents, overflow/underflow, long mantissas) — hence raw wire
# bytes here instead of a dump round-trip, which would normalize that away before the
# wire ever saw it.
#
# Reviewer explicitly waived error-message parity for this case (crit round 2, task 10).
# This test pins BOTH paths' actual current behavior, match or not — not asserting they
# should match, and not something to "fix" back into agreement.
@pytest.mark.parametrize(
    ('raw', 'equivalent_value', 'messages_match'),
    [
        (b'1.5', 1.5, True),  # plain decimal: wire text coincides with str(1.5)
        (b'1.0', 1.0, True),
        (b'-0.0', -0.0, True),
        (b'1e3', 1e3, False),  # exponent notation on the wire, not just a plain decimal
        (b'1e400', float('inf'), False),  # overflows to +inf, same as Python's own float parse
        (b'-1e400', float('-inf'), False),
        (b'1e-400', 0.0, False),  # underflows to 0.0
        (b'1.' + b'1' * 400, float('1.' + '1' * 400), False),  # very long mantissa
    ],
)
def test_int_rejects_float_for_int_message_divergence(raw, equivalent_value, messages_match):
    s = Serializer(int)
    sc = Serializer(int, codec=JSON)
    with pytest.raises(SchemaValidationError) as dict_err:
        s.load(equivalent_value)
    with pytest.raises(SchemaValidationError) as codec_err:
        sc.load(raw)
    dict_result = [(e.message, e.instance_path) for e in dict_err.value.errors]
    codec_result = [(e.message, e.instance_path) for e in codec_err.value.errors]
    # codec message always splices in the raw wire text verbatim, never a reformatted float.
    assert codec_result == [(f'{raw.decode()} is not of type "integer"', '')]
    assert (codec_result == dict_result) is messages_match


def test_int_bounded_rejects_float_message_divergence():
    # Same divergence as above, on a bounded int: "integer" type rejection fires before
    # Min/Max is ever reached (a float never passes the PyInt cast bounds-check gates on),
    # so both paths report the plain type error, not a bounds error — same coincidental match.
    typ = Annotated[int, Min(10), Max(100)]
    s = Serializer(typ)
    sc = Serializer(typ, codec=JSON)
    with pytest.raises(SchemaValidationError) as dict_err:
        s.load(1.5)
    with pytest.raises(SchemaValidationError) as codec_err:
        sc.load(b'1.5')
    dict_result = [(e.message, e.instance_path) for e in dict_err.value.errors]
    codec_result = [(e.message, e.instance_path) for e in codec_err.value.errors]
    assert codec_result == [('1.5 is not of type "integer"', '')]
    assert codec_result == dict_result


def test_int_malformed_float_text_raises_decode_error():
    # Same `Err(_)` arm as above, but the raw-text re-read itself fails (genuinely
    # malformed, not just float-shaped) -> DecodeError, never SchemaValidationError:
    # `take_number_str_known` propagates via `?` instead of reaching `wrong_type_err`.
    sc = Serializer(int, codec=JSON)
    with pytest.raises(serpyco_rs.DecodeError):
        sc.load(b'1e')


def test_union_all_fail_message_json_specific():
    # test_union_all_fail_parity strips the offending value's rendering before comparing
    # (raw wire text vs Python repr()); pin both literal renderings here instead — an
    # observed divergence, not the contract, so not something to fix. `strip_counter`
    # removes the same per-Serializer naming-counter artifact ("int | str1", ...).
    def strip_counter(msg):
        return re.sub(r'\d*"$', '"', msg)

    s = Serializer(int | str)
    sc = Serializer(int | str, codec=JSON)
    bad = [1, 2, 3]
    with pytest.raises(serpyco_rs.SchemaValidationError) as d:
        s.load(bad)
    with pytest.raises(serpyco_rs.SchemaValidationError) as c:
        sc.load(dump_any(JSON, bad))
    assert strip_counter(d.value.errors[0].message) == '[1, 2, 3] is not of type "int | str"'
    assert strip_counter(c.value.errors[0].message) == '[1,2,3] is not of type "int | str"'


# --- malformed-input (DecodeError) corpus -------------------------------------
#
# Loaded through a permissive `Any` type so only the syntax can fail.


@pytest.mark.parametrize(
    'bad',
    [
        b'',
        b'{',
        b'}',
        b'[1,2',
        b'"unterminated',
        b'{"a": 1,}',
        b'nul',
        b'1e',
        b'{"a"}',
        b'{,}',
        b'[,]',
        b'x',  # bare token: not a digit/'-' lead byte -> parser.peek() must reject it explicitly
        b'Infinity',  # jiter recognizes this lead byte but we never enable allow_inf_nan
        b'NaN',
    ],
)
def test_decode_error_corpus(bad):
    s = Serializer(Any, codec=JSON)
    with pytest.raises(serpyco_rs.DecodeError) as e:
        s.load(bad)
    assert isinstance(e.value.position, int)


def test_codec_literal_bool_roundtrip():
    # bool-valued Literal must decode its own dump output. Byte-exact because `true`/
    # `false` are JSON keyword literals — a binary codec would use its own encoding.
    s = Serializer(Literal[True, False], codec=JSON)
    sd = Serializer(Literal[True, False])
    assert s.dump(True) == b'true'
    assert s.dump(False) == b'false'
    assert s.load(b'true') is True
    assert s.load(b'false') is False
    assert s.load(b'true') is sd.load(True)  # parity with dict path


def test_codec_float_dump_rejects_bool():
    # dict-path dump is lenient (orjson emits `true`); codec dump validates types and
    # must not silently reinterpret a bool as the integer 1.
    s = Serializer(float, codec=JSON)
    with pytest.raises(serpyco_rs.SchemaValidationError):
        s.dump(True)
    # a plain int is still accepted for a float field
    assert s.dump(2) == b'2'
    assert json.loads(s.dump(1.5)) == 1.5


def test_json_dump_is_compact():
    # The JSON writer emits no whitespace between tokens — verified once via exact byte
    # comparison; a binary codec has no "whitespace" concept for its output at all.
    @dataclass
    class M:
        a: int

    assert Serializer(M, codec=JSON).dump(M(a=1)) == b'{"a":1}'


def test_entity_load_duplicate_key_last_wins():
    # A repeated wire key can't be represented as a Python dict (it collapses duplicates
    # before any codec sees it), so this needs a raw literal, not the dict-based sweep above.
    @dataclass
    class M:
        a: int
        b: str
        c: bool
        d: Optional[int] = None

    s = Serializer(M, codec=JSON)
    assert s.load(b'{"a": 9, "b": "x", "c": true, "a": 1, "d": 2}') == M(a=1, b='x', c=True, d=2)


# The format load paths look a string-valued Enum/Literal member up in a
# Rust-side map keyed by the wire text, instead of building a Python `str` and
# probing the load map with it. That map is only ever an accelerator, so it must
# hold nothing whose Python-level lookup could disagree with a byte comparison.


@parametrize_codec
def test_enum_with_a_str_subclass_value_matches_the_dict_path(codec):
    class NeverEqual(str):
        # A `str` subclass may define what equality means; a byte comparison
        # cannot see that, so such a member must not be resolved by one.
        def __eq__(self, other: object) -> bool:
            return False

        def __hash__(self) -> int:
            return hash('never-equal')

    class Weird(Enum):
        A = NeverEqual('a')

    codec_serializer = Serializer(Weird, codec=codec)
    dict_serializer = Serializer(Weird)

    with pytest.raises(SchemaValidationError):
        dict_serializer.load('a')
    with pytest.raises(SchemaValidationError):
        codec_serializer.load(dump_any(codec, 'a'))


@parametrize_codec
def test_literal_with_an_unencodable_value_still_builds(codec):
    # A lone surrogate has no UTF-8 form to key on. It must be skipped, not
    # turned into a construction error for the whole serializer.
    serializer = Serializer(Literal['ok', '\ud800'], codec=codec)
    assert serializer.load(dump_any(codec, 'ok')) == 'ok'


@parametrize_codec
def test_enum_with_an_unencodable_value_still_builds(codec):
    class Surrogate(Enum):
        OK = 'ok'
        BROKEN = '\ud800'

    serializer = Serializer(Surrogate, codec=codec)
    assert serializer.load(dump_any(codec, 'ok')) is Surrogate.OK


@parametrize_codec
def test_int_enum_from_string_is_unaffected(codec):
    # `try_cast_from_string` resolves int members through the load map; the
    # string cache holds none of them, so this has to keep working via the miss.
    class Numbers(IntEnum):
        ONE = 1

    serializer = Serializer(Numbers, codec=codec)
    assert serializer.load(dump_any(codec, 1)) is Numbers.ONE
    with pytest.raises(SchemaValidationError):
        serializer.load(dump_any(codec, 'nope'))


# JSON Schema tells booleans from numbers (`enum: [false]` rejects `0`), while a
# Python dict lookup does not (`0 == False`); load must follow the schema.


def _wire(codec: Optional[serpyco_rs.Codec], value: Any) -> Any:
    return value if codec is None else dump_any(codec, value)


@parametrize_codec_or_dict
@pytest.mark.parametrize('value', [0, 0.0])
def test_literal_false_rejects_zero(codec, value):
    serializer = Serializer(Literal[False], codec=codec)
    with pytest.raises(SchemaValidationError):
        serializer.load(_wire(codec, value))


@parametrize_codec_or_dict
@pytest.mark.parametrize('value', [1, 1.0])
def test_literal_true_rejects_one(codec, value):
    serializer = Serializer(Literal[True], codec=codec)
    with pytest.raises(SchemaValidationError):
        serializer.load(_wire(codec, value))


@parametrize_codec_or_dict
def test_literal_one_rejects_true(codec):
    serializer = Serializer(Literal[1], codec=codec)
    with pytest.raises(SchemaValidationError):
        serializer.load(_wire(codec, True))


@parametrize_codec_or_dict
def test_literal_one_accepts_float_one(codec):
    # JSON Schema treats 1 and 1.0 as equal, so only bool is singled out.
    serializer = Serializer(Literal[1], codec=codec)
    result = serializer.load(_wire(codec, 1.0))
    assert result == 1
    assert type(result) is int


@parametrize_codec_or_dict
def test_literal_zero_and_false_load_to_their_own_member(codec):
    serializer = Serializer(Literal[0, False], codec=codec)
    zero = serializer.load(_wire(codec, 0))
    assert zero == 0
    assert type(zero) is int
    assert serializer.load(_wire(codec, False)) is False


@parametrize_codec_or_dict
def test_literal_int_enum_member_rejects_true(codec):
    class Numbers(IntEnum):
        ONE = 1

    serializer = Serializer(Literal[Numbers.ONE], codec=codec)
    assert serializer.load(_wire(codec, 1)) is Numbers.ONE
    with pytest.raises(SchemaValidationError):
        serializer.load(_wire(codec, True))


@parametrize_codec_or_dict
def test_int_enum_rejects_true(codec):
    class Numbers(IntEnum):
        ONE = 1

    serializer = Serializer(Numbers, codec=codec)
    assert serializer.load(_wire(codec, 1)) is Numbers.ONE
    with pytest.raises(SchemaValidationError):
        serializer.load(_wire(codec, True))


@parametrize_codec_or_dict
def test_enum_with_bool_value_rejects_one(codec):
    class Flag(Enum):
        ON = True

    serializer = Serializer(Flag, codec=codec)
    assert serializer.load(_wire(codec, True)) is Flag.ON
    with pytest.raises(SchemaValidationError):
        serializer.load(_wire(codec, 1))


@parametrize_codec_or_dict
@pytest.mark.parametrize('bool_first', [True, False])
def test_enum_bool_member_does_not_collide_with_tuple_member(codec, bool_first):
    # `(1, None) == (True, None)`, so a bool member must not be keyed by a tuple.
    members = [('BOOL', True), ('TUPLE', (1, None))]
    Mixed = Enum('Mixed', members if bool_first else members[::-1])

    serializer = Serializer(Mixed, codec=codec)
    assert serializer.load(_wire(codec, True)) is Mixed.BOOL
    if codec is None:
        assert serializer.load(serializer.dump(Mixed.TUPLE)) is Mixed.TUPLE


@parametrize_codec
def test_load_codec_dict_too_few_properties(codec):
    s = Serializer(Annotated[dict[str, int], MinLength(2)], codec=codec)
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, {'a': 1}))
    assert e.value.errors == [ErrorItem(message="{'a': 1} has less than 2 properties", instance_path='')]


@parametrize_codec
def test_load_codec_dict_too_many_properties(codec):
    s = Serializer(Annotated[dict[str, int], MaxLength(1)], codec=codec)
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, {'a': 1, 'b': 2}))
    assert e.value.errors == [ErrorItem(message="{'a': 1, 'b': 2} has more than 1 properties", instance_path='')]


@parametrize_codec
def test_load_codec_dict_length_inclusive_boundary(codec):
    s = Serializer(Annotated[dict[str, int], MinLength(1), MaxLength(2)], codec=codec)
    assert s.load(dump_any(codec, {'a': 1})) == {'a': 1}
    assert s.load(dump_any(codec, {'a': 1, 'b': 2})) == {'a': 1, 'b': 2}


@parametrize_codec
def test_load_codec_dict_length_instance_path(codec):
    @dataclass
    class Holder:
        values: Annotated[dict[str, int], MaxLength(1)]

    s = Serializer(Holder, codec=codec)
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, {'values': {'a': 1, 'b': 2}}))
    assert e.value.errors == [ErrorItem(message="{'a': 1, 'b': 2} has more than 1 properties", instance_path='values')]


@parametrize_codec
def test_load_codec_string_pattern_match(codec):
    s = Serializer(Annotated[str, Pattern('^[a-z]+$')], codec=codec)
    assert s.load(dump_any(codec, 'abc')) == 'abc'


@parametrize_codec
def test_load_codec_string_pattern_mismatch(codec):
    s = Serializer(Annotated[str, Pattern('^[a-z]+$')], codec=codec)
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, 'abc1'))
    assert e.value.errors == [ErrorItem(message='"abc1" does not match "^[a-z]+$"', instance_path='')]


@parametrize_codec
def test_load_codec_dict_key_pattern(codec):
    s = Serializer(dict[Annotated[str, Pattern('^[a-z]+$')], int], codec=codec)
    assert s.load(dump_any(codec, {'ab': 1})) == {'ab': 1}
    with pytest.raises(SchemaValidationError) as e:
        s.load(dump_any(codec, {'ab': 1, 'A1': 2}))
    assert e.value.errors[0].message == '"A1" does not match "^[a-z]+$"'


@pytest.mark.parametrize('codec', [None, JSON, MSGPACK])
@pytest.mark.parametrize('typ', [Literal[1, True, 0, False], Literal[False, 0, True, 1]])
def test_literal_dump_tells_bool_from_int(typ, codec):
    data = [1, True, 0, False]
    assert repr(Serializer(list[typ], codec=codec).dump(data)) == repr(_wire(codec, data))


class _Scalars(Enum):
    TEXT = 'a"\x00ж' * 5
    BIG = 2**63
    SMALL = -(2**63)
    FLOAT = 1.5
    NONE = None
    LIST = (1, 'a')
    STR_SUBCLASS = _StrSubclass('sub"')


@parametrize_codec
def test_enum_and_literal_dump_match_any(codec):
    plain = Serializer(Any, codec=codec)
    for member in _Scalars:
        expected = plain.dump(member.value)
        assert Serializer(_Scalars, codec=codec).dump(member) == expected
        if isinstance(member.value, (str, int)):
            assert Serializer(Literal[member], codec=codec).dump(member) == expected
            assert Serializer(Literal[member.value], codec=codec).dump(member.value) == expected


@parametrize_codec
def test_literal_dump_accepts_an_equal_object(codec):
    text = 'long "text" ж'
    copy = ''.join(list(text))
    assert copy is not text
    serializer = Serializer(Literal[text, 7], codec=codec)
    assert serializer.dump(copy) == serializer.dump(_StrSubclass(text)) == serializer.dump(text)
    assert load_any(codec, serializer.dump(copy)) == text


@parametrize_codec
def test_enum_member_that_a_format_rejects_fails_on_dump(codec):
    class Values(Enum):
        SURROGATE = '\ud800'
        OK = 'ok'

    serializer = Serializer(Values, codec=codec)
    assert load_any(codec, serializer.dump(Values.OK)) == 'ok'
    with pytest.raises(UnicodeEncodeError):
        serializer.dump(Values.SURROGATE)
