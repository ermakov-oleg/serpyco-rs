from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal, Union

import pytest

from serpyco_rs import JSON, MSGPACK, SchemaValidationError, Serializer
from serpyco_rs.metadata import Discriminator, Max, MaxLength, Min, MinLength, Pattern

from tests._codecs import dump_any, parametrize_codec_or_dict

SECRET = 's3cr3t'


class Color(Enum):
    RED = 'red'


@dataclass
class Text:
    type: Literal['text']


@dataclass
class Image:
    type: Literal['image']


@dataclass
class Token:
    token: Annotated[str, Pattern('^tok_[a-z0-9]+$')]


def load_errors(codec, t, data):
    serializer = Serializer(t, hide_input_in_errors=True, codec=codec)
    raw = data if codec is None else dump_any(codec, data)
    with pytest.raises(SchemaValidationError) as exc_info:
        serializer.load(raw)
    return [(e.message, e.instance_path) for e in exc_info.value.errors]


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('t', 'data', 'message'),
    [
        pytest.param(int, SECRET, 'value is not of type "integer"', id='type'),
        pytest.param(Token, {'token': SECRET}, 'value does not match "^tok_[a-z0-9]+$"', id='pattern'),
        pytest.param(Annotated[str, MinLength(10)], SECRET, 'value is shorter than 10 characters', id='min-length'),
        pytest.param(Annotated[str, MaxLength(2)], SECRET, 'value is longer than 2 characters', id='max-length'),
        pytest.param(Annotated[int, Min(10)], 7, 'value is less than the minimum of 10', id='min'),
        pytest.param(Annotated[Decimal, Max(1)], '7', 'value is greater than the maximum of 1', id='max'),
        pytest.param(Annotated[list[str], MinLength(2)], [SECRET], 'value has less than 2 items', id='min-items'),
        pytest.param(Color, SECRET, 'value is not one of ["red"]', id='enum'),
        pytest.param(Literal['a'], SECRET, 'value is not one of ["a"]', id='literal'),
        pytest.param(
            Annotated[Union[Text, Image], Discriminator('type')],
            {'type': SECRET},
            'value is not one of ["text", "image"] discriminator values',
            id='discriminator',
        ),
        pytest.param(
            Annotated[Union[Text, Image], Discriminator('type')],
            {'type': 5},
            'value is not one of ["text", "image"] discriminator values',
            id='discriminator-not-str',
        ),
        pytest.param(Union[int, bool], SECRET, f'value is not of type "{Union[int, bool]!r}"', id='union'),
    ],
)
def test_message_hides_the_input(codec, t, data, message):
    errors = load_errors(codec, t, data)
    assert [m for m, _ in errors] == [message]
    assert SECRET not in repr(errors) and '5' not in repr(errors)


@parametrize_codec_or_dict
def test_path_and_field_names_are_kept(codec):
    assert load_errors(codec, list[Token], [{'token': 'tok_1'}, {'token': SECRET}]) == [
        ('value does not match "^tok_[a-z0-9]+$"', '1/token')
    ]
    assert load_errors(codec, Token, {}) == [('"token" is a required property', 'token')]


def test_dict_dump_message_hides_the_input():
    with pytest.raises(SchemaValidationError) as exc_info:
        Serializer(list[int], hide_input_in_errors=True).dump((SECRET,))  # type: ignore[arg-type]
    assert [e.message for e in exc_info.value.errors] == ['value is not of type "list"']


@pytest.mark.parametrize('codec', [JSON, MSGPACK], ids=['json', 'msgpack'])
def test_dump_message_hides_the_input(codec):
    with pytest.raises(SchemaValidationError) as exc_info:
        Serializer(list[int], hide_input_in_errors=True, codec=codec).dump([SECRET])  # type: ignore[list-item]
    assert [e.message for e in exc_info.value.errors] == ['value is not of type "integer"']


def test_shows_the_input_by_default():
    with pytest.raises(SchemaValidationError) as exc_info:
        Serializer(Token).load({'token': SECRET})
    assert [e.message for e in exc_info.value.errors] == [f'"{SECRET}" does not match "^tok_[a-z0-9]+$"']
