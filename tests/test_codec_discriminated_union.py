"""Codec dump of discriminated unions dispatches on the tag straight to the variant's streaming dump (#320)."""

from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Any, Literal, Optional, Union

import pytest
from serpyco_rs import Codec, SchemaValidationError, Serializer
from serpyco_rs.metadata import Alias, CamelCase, Discriminator

from tests._codecs import as_python, dump_any, parametrize_codec, parametrize_codec_or_dict


@dataclass
class Text:
    type: Literal['text']
    text: str
    size: Optional[int] = None


@dataclass
class Image:
    type: Literal['image']
    url: str
    alt: Optional[str] = None


Element = Annotated[Union[Text, Image], Discriminator('type')]


@dataclass
class TextBlock:
    type: Literal['TextBlock']
    text: str


@dataclass
class Container:
    type: Literal['Container']
    items: list['CardElement']
    style: Optional[str] = None


CardElement = Annotated[Union[TextBlock, Container], Discriminator('type')]


def assert_dump_matches_dict_path(tp: Any, value: Any, codec: Codec, **kwargs: Any) -> bytes:
    """Codec bytes equal the dict-path result re-encoded, i.e. `orjson.dumps(s.dump(v))` for JSON."""
    dumped = Serializer(tp, codec=codec, **kwargs).dump(value)
    assert dumped == dump_any(codec, Serializer(tp, **kwargs).dump(value))
    return dumped


@parametrize_codec
def test_flat(codec):
    for value in (Text('text', 'hi', 3), Image('image', 'https://x/1.png')):
        dumped = assert_dump_matches_dict_path(Element, value, codec)
        assert dumped == Serializer(type(value), codec=codec).dump(value)


@parametrize_codec
def test_omit_none(codec):
    for value in (Text('text', 'hi'), Text('text', 'hi', 3), Image('image', 'u')):
        assert_dump_matches_dict_path(Element, value, codec, omit_none=True)


@parametrize_codec
def test_list(codec):
    value = [Text('text', f'hello {i}', i) if i % 2 else Image('image', f'https://x/{i}.png') for i in range(10)]
    assert_dump_matches_dict_path(list[Element], value, codec)


@parametrize_codec
def test_recursive_tree(codec):
    value = Container(
        'Container',
        [
            TextBlock('TextBlock', 'title'),
            Container('Container', [TextBlock('TextBlock', 'a'), Container('Container', [])], style='emphasis'),
        ],
    )
    dumped = assert_dump_matches_dict_path(CardElement, value, codec)
    assert Serializer(CardElement, codec=codec).load(dumped) == value


@parametrize_codec
def test_optional(codec):
    assert_dump_matches_dict_path(Optional[Element], None, codec)
    assert_dump_matches_dict_path(Optional[Element], Text('text', 'hi'), codec)


@parametrize_codec
@pytest.mark.parametrize('tp', [Union[Element, str], Union[int, Element]])
def test_member_of_untagged_union(codec, tp):
    assert_dump_matches_dict_path(tp, Image('image', 'u'), codec)


@parametrize_codec_or_dict
def test_untagged_union_skips_tagged_member_for_foreign_object(codec):
    @dataclass
    class Other:
        type: str
        text: str
        size: Optional[int]
        extra: str

    # `Other` carries a valid tag and every `Text` field; duck typing alone would dump it as `Text`.
    s = Serializer(Union[Element, Other], codec=codec)
    other = Other('text', 'hi', None, 'e')
    assert as_python(codec, s.dump(other)) == {'type': 'text', 'text': 'hi', 'size': None, 'extra': 'e'}
    assert as_python(codec, s.dump(Text('text', 'hi'))) == {'type': 'text', 'text': 'hi', 'size': None}


@parametrize_codec
def test_variant_with_untagged_union_field(codec):
    @dataclass
    class Obj:
        v: int

    @dataclass
    class Box:
        type: Literal['box']
        f: Union[str, Obj]

    tp = Annotated[Union[Box, Text], Discriminator('type')]
    assert_dump_matches_dict_path(tp, Box('box', 'hi'), codec)
    dumped = assert_dump_matches_dict_path(tp, Box('box', Obj(3)), codec)
    assert Serializer(tp, codec=codec).load(dumped) == Box('box', Obj(3))


class Kind(Enum):
    A = 'a'
    B = 'b'


class StrKind(str, Enum):
    A = 'a'
    B = 'b'

    # What `StrEnum` does: `str()` is the value, not `StrKind.A`.
    __str__ = str.__str__


@parametrize_codec
@pytest.mark.parametrize('kind', [Kind, StrKind])
def test_enum_discriminator(codec, kind):
    @dataclass
    class A:
        type: Literal[kind.A]  # type: ignore[valid-type]
        x: int

    @dataclass
    class B:
        type: Literal[kind.B]  # type: ignore[valid-type]
        y: str

    tp = Annotated[Union[A, B], Discriminator('type')]
    for value in (A(kind.A, 1), B(kind.B, 'y')):
        dumped = assert_dump_matches_dict_path(tp, value, codec)
        assert Serializer(tp, codec=codec).load(dumped) == value


@parametrize_codec
def test_camel_case_discriminator(codec):
    @dataclass
    class A:
        obj_type: Literal['a']
        some_value: int

    @dataclass
    class B:
        obj_type: Literal['b']

    tp = Annotated[Union[A, B], Discriminator('obj_type'), CamelCase]
    dumped = assert_dump_matches_dict_path(tp, A('a', 1), codec)
    assert Serializer(tp, codec=codec).load(dumped) == A('a', 1)


class NoTag:
    pass


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('value', 'message', 'path'),
    [
        (NoTag(), '"type" is a required property', '1/type'),
        (None, '"type" is a required property', '1/type'),
        (Text('zzz', 'hi'), '"zzz" is not one of ["text", "image"] discriminator values', '1'),  # type: ignore[arg-type]
        (Text(5, 'hi'), '"5" is not one of ["text", "image"] discriminator values', '1'),  # type: ignore[arg-type]
        (Image('text', 'u'), '"Image(type=\'text\', url=\'u\', alt=None)" is not of type "Text"', '1'),  # type: ignore[arg-type]
    ],
)
def test_invalid_value_errors_match_dict_path(codec, value, message, path):
    with pytest.raises(SchemaValidationError) as e:
        Serializer(list[Element], codec=codec).dump([Text('text', 'ok'), value])
    assert [(err.message, err.instance_path) for err in e.value.errors] == [(message, path)]


@parametrize_codec
def test_variant_fields_are_validated_like_a_plain_entity(codec):
    # The dict path passes an unchecked scalar through; codec dump of the variant validates it,
    # as codec dump of the variant class on its own does.
    value = Text('text', 'hi', 'big')  # type: ignore[arg-type]
    for tp in (Element, Text):
        with pytest.raises(SchemaValidationError) as e:
            Serializer(tp, codec=codec).dump(value)
        assert [err.message for err in e.value.errors] == ['"big" is not of type "integer"']


@dataclass
class Shadowed:
    skip: Optional[str] = None
    other: Annotated[str, Alias('type')] = 'b'
    type: Literal['a'] = 'a'


@dataclass
class Plain:
    type: Literal['b'] = 'b'


@parametrize_codec
def test_variant_with_duplicate_wire_key_round_trips(codec):
    # Two fields on one wire key: the dict path keeps the last, so the codec dump must too,
    # or the tag is written twice and load picks the other variant (#343).
    serializer = Serializer(Annotated[Union[Shadowed, Plain], Discriminator('type')], omit_none=True, codec=codec)
    raw = serializer.dump(Shadowed())
    assert raw == dump_any(codec, {'type': 'a'})
    assert serializer.load(raw) == Shadowed()
