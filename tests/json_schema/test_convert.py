from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal, Optional, TypedDict, Union
from uuid import UUID

import pytest
from serpyco_rs import JsonSchemaBuilder, Serializer
from serpyco_rs.metadata import (
    Alias,
    CamelCase,
    CustomEncoder,
    Discriminator,
    Max,
    MaxLength,
    Min,
    MinLength,
    OmitNone,
    Pattern,
)
from typing_extensions import Never


@pytest.fixture
def ns(request) -> str:
    return f'tests.json_schema.test_convert.{request.node.name}'


def test_to_json_schema(ns):
    class EnumCls(Enum):
        a = 'a'

    @dataclass
    class InnerData:
        """Some important entity"""

        foo_filed: str

    @dataclass
    class OtherInnerData:
        """OtherInnerData"""

        optional_filed: Optional[InnerData] = None

    class AnotherInnerData(TypedDict):
        """AnotherInnerData"""

        bar: str

    @dataclass
    class Data:
        """Docs"""

        a: Annotated[int, Min(0), Max(10)]
        """A field with bounds"""
        b: float
        c: Decimal
        d: bool
        e: Annotated[str, MinLength(1), MaxLength(5)]
        f: UUID
        g: time
        h: datetime
        i: EnumCls
        j: InnerData
        k: list[int]
        l: tuple[int, str, InnerData]
        m: dict[str, int]
        n: Any
        o: Annotated[InnerData, CamelCase]
        p: Annotated[OtherInnerData, OmitNone]
        q: AnotherInnerData
        some_filed: Annotated[str, Alias('fooFiled')]

    serializer = Serializer(Data)

    assert serializer.get_json_schema() == {
        '$ref': f'#/components/schemas/{ns}.<locals>.Data',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                f'{ns}.<locals>.Data': {
                    'description': 'Docs',
                    'properties': {
                        'a': {
                            'description': 'A field with bounds',
                            'maximum': 10,
                            'minimum': 0,
                            'type': 'integer',
                            'format': 'int64',
                        },
                        'b': {'type': 'number'},
                        'c': {
                            'oneOf': [{'type': 'string', 'format': 'decimal'}, {'type': 'number', 'format': 'decimal'}]
                        },
                        'd': {'type': 'boolean'},
                        'e': {'maxLength': 5, 'minLength': 1, 'type': 'string'},
                        'f': {'format': 'uuid', 'type': 'string'},
                        'g': {
                            'format': 'time',
                            'type': 'string',
                        },
                        'h': {
                            'format': 'date-time',
                            'type': 'string',
                        },
                        'i': {'enum': ['a'], 'type': 'string'},
                        'j': {'$ref': f'#/components/schemas/{ns}.<locals>.InnerData'},
                        'k': {'items': {'type': 'integer', 'format': 'int64'}, 'type': 'array'},
                        'l': {
                            'maxItems': 3,
                            'minItems': 3,
                            'prefixItems': [
                                {'type': 'integer', 'format': 'int64'},
                                {'type': 'string'},
                                {'$ref': f'#/components/schemas/{ns}.<locals>.InnerData'},
                            ],
                            'type': 'array',
                        },
                        'm': {'additionalProperties': {'type': 'integer', 'format': 'int64'}, 'type': 'object'},
                        'n': {},
                        'p': {'$ref': f'#/components/schemas/{ns}.<locals>.OtherInnerData'},
                        'o': {'$ref': f'#/components/schemas/{ns}.<locals>.InnerData1'},
                        'q': {'$ref': f'#/components/schemas/{ns}.<locals>.AnotherInnerData'},
                        'fooFiled': {'type': 'string'},
                    },
                    'required': [
                        'a',
                        'b',
                        'c',
                        'd',
                        'e',
                        'f',
                        'g',
                        'h',
                        'i',
                        'j',
                        'k',
                        'l',
                        'm',
                        'n',
                        'o',
                        'p',
                        'q',
                        'fooFiled',
                    ],
                    'type': 'object',
                },
                f'{ns}.<locals>.InnerData': {
                    'description': 'Some important entity',
                    'properties': {'foo_filed': {'type': 'string'}},
                    'required': ['foo_filed'],
                    'type': 'object',
                },
                f'{ns}.<locals>.InnerData2': {
                    'description': 'Some important entity',
                    'properties': {'foo_filed': {'type': 'string'}},
                    'required': ['foo_filed'],
                    'type': 'object',
                },
                f'{ns}.<locals>.InnerData1': {
                    'description': 'Some important entity',
                    'properties': {'fooFiled': {'type': 'string'}},
                    'required': ['fooFiled'],
                    'type': 'object',
                },
                f'{ns}.<locals>.OtherInnerData': {
                    'description': 'OtherInnerData',
                    'properties': {
                        'optional_filed': {
                            'anyOf': [
                                {'type': 'null'},
                                {'$ref': f'#/components/schemas/{ns}.<locals>.InnerData2'},
                            ]
                        }
                    },
                    'type': 'object',
                },
                f'{ns}.<locals>.AnotherInnerData': {
                    'description': 'AnotherInnerData',
                    'properties': {'bar': {'type': 'string'}},
                    'required': ['bar'],
                    'type': 'object',
                },
            },
        },
    }


def test_to_json_schema__new_union_syntax():
    @dataclass
    class Data:
        """Docs"""

        a: int | None

    serializer = Serializer(Data)

    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__new_union_syntax.<locals>.Data',
        'components': {
            'schemas': {
                'tests.json_schema.test_convert.test_to_json_schema__new_union_syntax.<locals>.Data': {
                    'description': 'Docs',
                    'properties': {'a': {'anyOf': [{'type': 'null'}, {'type': 'integer', 'format': 'int64'}]}},
                    'required': ['a'],
                    'type': 'object',
                }
            },
        },
    }


@dataclass
class TreeNode:
    """Node"""

    data: str
    left: Optional['TreeNode'] = None
    right: Optional['TreeNode'] = None


def test_to_json_schema__recursive_type():
    serializer = Serializer(TreeNode)

    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$ref': '#/components/schemas/tests.json_schema.test_convert.TreeNode',
        'components': {
            'schemas': {
                'tests.json_schema.test_convert.TreeNode': {
                    'description': 'Node',
                    'properties': {
                        'data': {'type': 'string'},
                        'left': {
                            'anyOf': [
                                {'type': 'null'},
                                {'$ref': '#/components/schemas/tests.json_schema.test_convert.TreeNode'},
                            ]
                        },
                        'right': {
                            'anyOf': [
                                {'type': 'null'},
                                {'$ref': '#/components/schemas/tests.json_schema.test_convert.TreeNode'},
                            ]
                        },
                    },
                    'required': ['data'],
                    'type': 'object',
                }
            }
        },
    }


def test_to_json_schema__literal():
    class BarEnum(Enum):
        bar = 'bar'

    serializer = Serializer(Literal['foo', 1, BarEnum.bar])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'enum': ['foo', 1, 'bar'],
    }


def test_to_json_schema__tagged_union():
    @dataclass
    class Foo:
        val: int
        type: Literal['foo']

    @dataclass
    class Bar:
        val: str
        type: Literal['bar'] = 'bar'

    class BuzEnum(Enum):
        buz = 'buz'

    @dataclass
    class Baz:
        val: float
        type: Literal[BuzEnum.buz] = BuzEnum.buz

    @dataclass
    class Base:
        field: Annotated[Union[Foo, Bar, Baz], Discriminator('type')]

    serializer = Serializer(Base)
    assert serializer.get_json_schema() == {
        '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Base',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                'tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Bar': {
                    'properties': {'type': {'enum': ['bar']}, 'val': {'type': 'string'}},
                    'required': ['val', 'type'],
                    'type': 'object',
                },
                'tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Base': {
                    'properties': {
                        'field': {
                            'discriminator': {
                                'mapping': {
                                    'bar': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Bar',
                                    'buz': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Baz',
                                    'foo': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Foo',
                                },
                                'propertyName': 'type',
                            },
                            'oneOf': [
                                {
                                    '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Foo'
                                },
                                {
                                    '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Bar'
                                },
                                {
                                    '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Baz'
                                },
                            ],
                        }
                    },
                    'required': ['field'],
                    'type': 'object',
                },
                'tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Baz': {
                    'properties': {'type': {'enum': ['buz']}, 'val': {'type': 'number'}},
                    'required': ['val', 'type'],
                    'type': 'object',
                },
                'tests.json_schema.test_convert.test_to_json_schema__tagged_union.<locals>.Foo': {
                    'properties': {'type': {'enum': ['foo']}, 'val': {'type': 'integer', 'format': 'int64'}},
                    'required': ['val', 'type'],
                    'type': 'object',
                },
            }
        },
    }


def test_to_json_schema__union():
    @dataclass
    class Foo:
        val: int

    @dataclass
    class Bar:
        val: str

    @dataclass
    class Base:
        field: Union[Foo, Bar, str]

    serializer = Serializer(Base)
    assert serializer.get_json_schema() == {
        '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__union.<locals>.Base',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                'tests.json_schema.test_convert.test_to_json_schema__union.<locals>.Bar': {
                    'properties': {'val': {'type': 'string'}},
                    'required': ['val'],
                    'type': 'object',
                },
                'tests.json_schema.test_convert.test_to_json_schema__union.<locals>.Base': {
                    'properties': {
                        'field': {
                            'anyOf': [
                                {
                                    '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__union.<locals>.Foo'
                                },
                                {
                                    '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__union.<locals>.Bar'
                                },
                                {'type': 'string'},
                            ],
                        }
                    },
                    'required': ['field'],
                    'type': 'object',
                },
                'tests.json_schema.test_convert.test_to_json_schema__union.<locals>.Foo': {
                    'properties': {'val': {'type': 'integer', 'format': 'int64'}},
                    'required': ['val'],
                    'type': 'object',
                },
            }
        },
    }


def test_to_json_schema__force_none_as_default_for_optional():
    @dataclass
    class Data:
        a: Optional[int]

    serializer = Serializer(Data, force_default_for_optional=True)
    assert serializer.get_json_schema() == {
        '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__force_none_as_default_for_optional.<locals>.Data',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                'tests.json_schema.test_convert.test_to_json_schema__force_none_as_default_for_optional.<locals>.Data': {
                    'properties': {'a': {'anyOf': [{'type': 'null'}, {'type': 'integer', 'format': 'int64'}]}},
                    'type': 'object',
                }
            }
        },
    }


def test_to_json_schema__bytes():
    @dataclass
    class Data:
        a: bytes

    serializer = Serializer(Data)
    assert serializer.get_json_schema() == {
        '$ref': '#/components/schemas/tests.json_schema.test_convert.test_to_json_schema__bytes.<locals>.Data',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                'tests.json_schema.test_convert.test_to_json_schema__bytes.<locals>.Data': {
                    'properties': {'a': {'type': 'string', 'format': 'binary'}},
                    'type': 'object',
                    'required': ['a'],
                }
            }
        },
    }


def test_to_json_schema__no_ref_sharing_between_different_generic_instances():
    @dataclass
    class Data:
        a: list[str]
        b: list[str]

    prefix = 'tests.json_schema.test_convert.test_to_json_schema__no_ref_sharing_between_different_generic_instances'
    ref = f'{prefix}.<locals>.Data'
    serializer = Serializer(Data)
    assert serializer.get_json_schema() == {
        '$ref': f'#/components/schemas/{ref}',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                ref: {
                    'properties': {
                        'a': {
                            'items': {'type': 'string'},
                            'type': 'array',
                        },
                        'b': {
                            'items': {'type': 'string'},
                            'type': 'array',
                        },
                    },
                    'type': 'object',
                    'required': ['a', 'b'],
                }
            }
        },
    }


def test_to_json_schema__enums_have_some_namespace_repr():
    class Foo(Enum):
        a = 'a'

    class NewNamespace:
        class Foo(Enum):
            b = 'b'

    assert repr(Foo) == repr(NewNamespace.Foo)

    serializer = Serializer(Union[Foo, NewNamespace.Foo])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'anyOf': [
            {
                'enum': [
                    'a',
                ],
                'type': 'string',
            },
            {
                'enum': [
                    'b',
                ],
                'type': 'string',
            },
        ],
    }


def test_enum_x_attrs():
    class EnumCls(Enum):
        a = 'a'
        """a docstring"""

    serializer = Serializer(EnumCls)
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'enum': ['a'],
        'type': 'string',
        'x-a': 'a docstring',
    }


def test_enum_multiply_types():
    class EnumCls(Enum):
        a = 'a'
        """a docstring"""
        b = 1
        """b docstring"""

    serializer = Serializer(EnumCls)
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'enum': ['a', 1],
        'x-a': 'a docstring',
        'x-1': 'b docstring',
    }


def test_array_length():
    serializer = Serializer(Annotated[list[int], MinLength(1), MaxLength(10)])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'type': 'array',
        'items': {'type': 'integer', 'format': 'int64'},
        'minItems': 1,
        'maxItems': 10,
    }


class _Key(Enum):
    A = 'a'
    ONE = 1
    INF = float('inf')
    NOT_A_JSON_KEY = b'b'


class _BytesKey(Enum):
    B = b'b'


@pytest.mark.parametrize(
    ['key', 'expected'],
    [
        (Annotated[str, MinLength(2), Pattern('^a')], {'type': 'string', 'minLength': 2, 'pattern': '^a'}),
        (Literal['a', 1, True], {'enum': ['a', '1', 'true']}),
        (_Key, {'enum': ['a', '1', 'inf']}),
        (int, {'type': 'string', 'pattern': '^-?(0|[1-9][0-9]*)$'}),
        (UUID, {'type': 'string', 'format': 'uuid'}),
        (date, {'type': 'string', 'format': 'date'}),
    ],
)
def test_dict_property_names(key, expected):
    assert Serializer(dict[key, str]).get_json_schema()['propertyNames'] == expected


@pytest.mark.parametrize(
    'key', [str, Any, Union[int, str], _BytesKey, Annotated[int, CustomEncoder(serialize=str, deserialize=int)]]
)
def test_dict_property_names__not_described(key):
    assert 'propertyNames' not in Serializer(dict[key, str]).get_json_schema()


def test_dict_length():
    serializer = Serializer(Annotated[dict[str, int], MinLength(1), MaxLength(10)])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'type': 'object',
        'additionalProperties': {'type': 'integer', 'format': 'int64'},
        'minProperties': 1,
        'maxProperties': 10,
    }


def test_string_pattern():
    serializer = Serializer(Annotated[str, Pattern('^[a-z]+$')])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'type': 'string',
        'pattern': '^[a-z]+$',
    }


def test_json_schema__exclusive_bounds():
    serializer = Serializer(Annotated[int, Min(0, inclusive=False), Max(10, inclusive=False)])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'type': 'integer',
        'format': 'int64',
        'exclusiveMinimum': 0,
        'exclusiveMaximum': 10,
    }


def test_json_schema__inclusive_bounds():
    serializer = Serializer(Annotated[int, Min(0), Max(10)])
    assert serializer.get_json_schema() == {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'type': 'integer',
        'format': 'int64',
        'minimum': 0,
        'maximum': 10,
    }


def test_one_dataclass_with_different_annotations__should_generate_different_schemas():
    @dataclass
    class Foo:
        filed_name: str

    @dataclass
    class Bar:
        foo1: Foo
        foo2: Annotated[Foo, CamelCase]

    schema = Serializer(Bar)
    name_prefix = (
        'tests.json_schema.test_convert.'
        'test_one_dataclass_with_different_annotations__should_generate_different_schemas.<locals>'
    )
    assert schema.get_json_schema() == {
        '$ref': f'#/components/schemas/{name_prefix}.Bar',
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        'components': {
            'schemas': {
                f'{name_prefix}.Bar': {
                    'properties': {
                        'foo1': {'$ref': f'#/components/schemas/{name_prefix}.Foo'},
                        'foo2': {'$ref': f'#/components/schemas/{name_prefix}.Foo1'},
                    },
                    'required': ['foo1', 'foo2'],
                    'type': 'object',
                },
                f'{name_prefix}.Foo': {
                    'properties': {'filed_name': {'type': 'string'}},
                    'required': ['filed_name'],
                    'type': 'object',
                },
                f'{name_prefix}.Foo1': {
                    'properties': {'filedName': {'type': 'string'}},
                    'required': ['filedName'],
                    'type': 'object',
                },
            }
        },
    }


class TestJsonSchemaBuilder:
    def test_build__use_custom_ref_prefix(self):
        @dataclass
        class Data:
            a: int

        serializer = Serializer(Data)
        schema_builder = JsonSchemaBuilder(ref_prefix='#/foo/bar')
        schema = schema_builder.build(serializer)
        definitions = schema_builder.get_definitions()

        assert schema == {
            '$ref': '#/foo/bar/tests.json_schema.test_convert.TestJsonSchemaBuilder.test_build__use_custom_ref_prefix.<locals>.Data',
        }

        assert definitions == {
            'tests.json_schema.test_convert.TestJsonSchemaBuilder.test_build__use_custom_ref_prefix.<locals>.Data': {
                'properties': {'a': {'type': 'integer', 'format': 'int64'}},
                'required': ['a'],
                'type': 'object',
            }
        }

    def test_build__keeps_classes_of_one_name_apart_across_serializers(self):
        def item(field: type) -> type:
            @dataclass
            class Item:
                v: field  # type: ignore[valid-type]

            return Item

        int_item, str_item = item(int), item(str)

        @dataclass
        class Orders:
            items: list[int_item]  # type: ignore[valid-type]

        @dataclass
        class Users:
            items: list[str_item]  # type: ignore[valid-type]

        name = 'tests.json_schema.test_convert.TestJsonSchemaBuilder.test_build__keeps_classes_of_one_name_apart_across_serializers.<locals>.item.<locals>.Item'
        builder = JsonSchemaBuilder()
        for _ in range(3):
            builder.build(Serializer(Orders))
            builder.build(Serializer(Users))
        definitions = builder.get_definitions()
        assert definitions[name]['properties'] == {'v': {'type': 'integer', 'format': 'int64'}}
        assert definitions[f'{name}1']['properties'] == {'v': {'type': 'string'}}
        assert f'{name}2' not in definitions

    @pytest.mark.parametrize('pet_first', [True, False])
    def test_build__keeps_a_discriminated_member_apart_from_the_class_used_plainly(self, pet_first):
        @dataclass
        class Cat:
            kind: Literal['cat'] = 'cat'

        @dataclass
        class Dog:
            kind: Literal['dog'] = 'dog'

        pet = Annotated[Union[Cat, Dog], Discriminator('kind')]
        fields = {'pet': pet, 'plain': Cat} if pet_first else {'plain': Cat, 'pet': pet}
        Pair = dataclass(type('Pair', (), {'__annotations__': fields}))

        schema = Serializer(Pair).get_json_schema()['components']['schemas']
        refs = schema[next(k for k in schema if k.endswith('.Pair'))]['properties']
        plain = schema[refs['plain']['$ref'].removeprefix('#/components/schemas/')]
        member = schema[refs['pet']['oneOf'][0]['$ref'].removeprefix('#/components/schemas/')]
        assert 'required' not in plain
        assert member['required'] == ['kind']

    def test_build__shares_a_discriminated_member_whose_tag_has_no_default(self):
        @dataclass
        class Cat:
            kind: Literal['cat']

        @dataclass
        class Dog:
            kind: Literal['dog']

        @dataclass
        class Pair:
            pet: Annotated[Union[Cat, Dog], Discriminator('kind')]
            plain: Cat

        schema = Serializer(Pair).get_json_schema()['components']['schemas']
        assert sorted(k.rsplit('.', 1)[1] for k in schema) == ['Cat', 'Dog', 'Pair']

    def test_build__add_dialect_uri(self):
        serializer = Serializer(int)
        schema_builder = JsonSchemaBuilder(add_dialect_uri=True)
        schema = schema_builder.build(serializer)

        assert schema == {
            'type': 'integer',
            'format': 'int64',
            '$schema': 'https://json-schema.org/draft/2020-12/schema',
        }
        assert schema_builder.get_definitions() == {}


def test_to_json_schema__never():
    """Test that Never type generates a schema that matches nothing"""

    @dataclass
    class DataWithNever:
        value: Never

    serializer = Serializer(DataWithNever)
    schema = serializer.get_json_schema()

    assert schema['components']['schemas'][
        'tests.json_schema.test_convert.test_to_json_schema__never.<locals>.DataWithNever'
    ] == {
        'properties': {
            'value': {'not': {}},
        },
        'required': ['value'],
        'type': 'object',
    }
