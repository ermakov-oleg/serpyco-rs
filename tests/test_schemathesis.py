"""`load` against our own JSON Schema (#342): Schemathesis generates bodies that match a schema and
bodies that break it, and `load` must accept the first and reject the second.

Schemathesis tests HTTP APIs, so each type is declared as an operation of an OpenAPI document. No
server is involved: the generated body goes straight to `load`.
"""

import datetime
import enum
import json
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal, TypedDict

import pytest
from hypothesis import strategies as st
from serpyco_rs import JSON, Serializer, ValidationError
from serpyco_rs.metadata import Alias, Discriminator, Max, MaxLength, Min, MinLength, Pattern


schemathesis = pytest.importorskip('schemathesis')
jsonschema_rs = pytest.importorskip('jsonschema_rs')
NotSet = pytest.importorskip('schemathesis.core').NotSet


class Color(enum.Enum):
    RED = 'red'
    TWO = 2


class Point(TypedDict):
    x: int
    y: float


@dataclass
class Item:
    count: int
    name: Annotated[str | None, Alias('itemName')] = None


@dataclass
class Tree:
    name: str
    children: list['Tree'] = field(default_factory=list)


@dataclass
class Cat:
    type: Literal['cat']
    lives: int


@dataclass
class Dog:
    type: Literal['dog']
    name: str


TYPES: dict[str, Any] = {
    'any': Any,
    'bool': bool,
    'int': int,
    'int_bounds': Annotated[int, Min(1), Max(10)],
    'int_exclusive_bounds': Annotated[int, Min(1, inclusive=False), Max(10, inclusive=False)],
    'float': float,
    'float_bounds': Annotated[float, Min(0), Max(1)],
    'str': str,
    'str_length': Annotated[str, MinLength(2), MaxLength(4)],
    'str_pattern': Annotated[str, Pattern('^a+$')],
    'str_pattern_unanchored': Annotated[str, Pattern('a+')],
    'decimal': Decimal,
    'uuid': uuid.UUID,
    'date': datetime.date,
    'time': datetime.time,
    'datetime': datetime.datetime,
    'enum': Color,
    'literal': Literal['a', 1, True],
    'optional': int | None,
    'union': int | str,
    'union_float': float | str,
    'union_entities': Item | Tree,
    'tagged_union': Annotated[Cat | Dog, Discriminator('type')],
    'list': Annotated[list[int], MinLength(1), MaxLength(3)],
    'tuple': tuple[int, str],
    'tuple_variable': tuple[int, ...],
    'typed_dict': Point,
    'entity': Item,
    'recursive_entity': Tree,
    'dict': Annotated[dict[str, int], MinLength(1), MaxLength(2)],
    'dict_str_pattern': dict[Annotated[str, Pattern('^a+$')], int],
    'dict_literal': dict[Literal['a', 'b'], int],
    'dict_date': dict[datetime.date, int],
    'dict_uuid': dict[uuid.UUID, int],
    'dict_int': dict[int, int],
    'dict_enum': dict[Color, int],
}
# Outside JSON the keys are objects of the key type, which no JSON body can hold.
JSON_ONLY = {'dict_int', 'dict_enum'}

DECIMAL = re.compile(r'[+-]?(inf(inity)?|s?nan[0-9]*|([0-9]+\.?[0-9]*|\.[0-9]+)(e[+-]?[0-9]+)?)', re.I | re.A)
TIME = re.compile(r'([01]\d|2[0-3]):[0-5]\d(:[0-5]\d([.,]\d+)?)?(z|[+-]\d\d:?\d\d)?', re.I | re.A)


def _is_date(value: str) -> bool:
    try:
        return datetime.date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _is_uuid(value: str) -> bool:
    try:
        return bool(uuid.UUID(value))
    except ValueError:
        return False


STRICT_FORMATS = {'decimal': lambda s: DECIMAL.fullmatch(s) is not None}
# `load` also takes a missing UTC offset or seconds and other UUID spellings, which RFC 3339 and RFC 4122 do not.
LENIENT_FORMATS = STRICT_FORMATS | {
    'date-time': lambda s: _is_date(s[:10]) and s[10:11] in set('Tt _') and TIME.fullmatch(s[11:]) is not None,
    'time': lambda s: TIME.fullmatch(s) is not None,
    'uuid': _is_uuid,
}


def _validator(schema: dict[str, Any], formats: dict[str, Any]) -> Any:
    return jsonschema_rs.Draft202012Validator(schema, validate_formats=True, formats=formats)


def _openapi(schemas: dict[str, dict[str, Any]]) -> dict[str, Any]:
    paths, components = {}, {}
    for name, schema in schemas.items():
        body = {k: v for k, v in schema.items() if k not in ('$schema', 'components')}
        components.update(schema.get('components', {}).get('schemas', {}))
        content = {'application/json': {'schema': body}}
        paths[f'/{name}'] = {
            'post': {'operationId': name, 'requestBody': {'required': True, 'content': content}, 'responses': {}}
        }
    return {
        'openapi': '3.1.0',
        'info': {'title': 'serpyco-rs', 'version': '1'},
        'paths': paths,
        'components': {'schemas': components},
    }


schemathesis.openapi.format('decimal', st.decimals().map(str))

SCHEMAS = {name: Serializer(t).get_json_schema() for name, t in TYPES.items()}
SERIALIZERS = {name: (Serializer(t), Serializer(t, codec=JSON)) for name, t in TYPES.items()}
api = schemathesis.openapi.from_dict(_openapi(SCHEMAS))


def _integral_floats_as_ints(value: Any) -> Any:
    """`1.0` is an integer to JSON Schema and not to `load`; write it the way both agree on."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_integral_floats_as_ints(v) for v in value]
    if isinstance(value, dict):
        return {k: _integral_floats_as_ints(v) for k, v in value.items()}
    return value


def _accepts(serializer: Serializer[Any], data: Any) -> bool:
    try:
        serializer.load(data)
    except ValidationError:
        return False
    return True


def _check(name: str, body: Any) -> bool:
    from_dict, from_json = SERIALIZERS[name]
    accepted = _accepts(from_json, json.dumps(body).encode())
    accepted_from_dict = _accepts(from_dict, body)
    if name not in JSON_ONLY:
        assert accepted_from_dict == accepted, 'the dict and JSON paths disagree'
    if accepted:
        assert _validator(SCHEMAS[name], LENIENT_FORMATS).is_valid(body), 'load accepts, schema does not'
    else:
        assert not _validator(SCHEMAS[name], STRICT_FORMATS).is_valid(body), 'schema accepts, load does not'
    return accepted


@api.parametrize()
def test_load_agrees_with_json_schema(case):
    # A missing body and a body that is not JSON have nothing to check against the schema.
    if not isinstance(case.body, (NotSet, bytes)):
        _check(case.operation.definition.raw['operationId'], _integral_floats_as_ints(case.body))


# Schemathesis breaks the values of a dict but not its keys.
@pytest.mark.parametrize(
    ['name', 'key'],
    [
        ('dict_str_pattern', 'b'),
        ('dict_literal', 'c'),
        ('dict_date', '86400'),
        ('dict_uuid', 'x'),
        ('dict_int', '+1'),
        ('dict_int', '1.0'),
        ('dict_enum', 'blue'),
    ],
)
def test_invalid_dict_key(name, key):
    assert not _check(name, {key: 1})
