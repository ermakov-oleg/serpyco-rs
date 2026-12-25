import typing
from enum import Enum
from functools import singledispatch
from typing import Any, TypeGuard

from .. import _type_info
from .._utils import get_attributes_doc
from ._consts import DEFAULT_REF_PREFIX, SCHEMA_VERSION
from ._entities import (
    ArrayType,
    Boolean,
    Config,
    DiscriminatedUnionType,
    Discriminator,
    IntegerType,
    Null,
    NumberType,
    ObjectType,
    RefType,
    Schema,
    StringType,
)


if typing.TYPE_CHECKING:
    from .._main import Serializer


class JsonSchemaBuilder:
    def __init__(self, add_dialect_uri: bool = False, ref_prefix: str = DEFAULT_REF_PREFIX):
        self._definitions: dict[str, Any] = {}
        self._ref_prefix = ref_prefix.rstrip('/')
        self._add_dialect_uri = add_dialect_uri
        self._config = Config(ref_prefix=ref_prefix)

    def build(self, serializer: 'Serializer[Any]') -> dict[str, Any]:
        schema = to_json_schema(serializer._type_info, config=self._config)
        schema_def = schema.dump(self._definitions)
        if self._add_dialect_uri:
            schema_def['$schema'] = SCHEMA_VERSION
        return schema_def

    def get_definitions(self) -> dict[str, Any]:
        return self._definitions


def get_json_schema(t: _type_info.BaseType) -> dict[str, Any]:
    schema = to_json_schema(t, config=Config())
    definitions: dict[str, Any] = {}
    schema_def = schema.dump(definitions)
    components = {'components': {'schemas': definitions}} if definitions else {}
    return {
        '$schema': SCHEMA_VERSION,
        **schema_def,
        **components,
    }


@singledispatch
def to_json_schema(_: Any, doc: str | None = None, *, config: Config) -> Schema:
    return Schema(description=doc, config=config)


@to_json_schema.register
def _(arg: _type_info.StringType, doc: str | None = None, *, config: Config) -> Schema:
    return StringType(
        minLength=arg.min_length,
        maxLength=arg.max_length,
        pattern=arg.pattern,
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.NoneType, doc: str | None = None, *, config: Config) -> Schema:
    return Null(config=config, json_schema_extensions=arg.json_schema_extensions)


@to_json_schema.register
def _(arg: _type_info.NeverType, doc: str | None = None, *, config: Config) -> Schema:
    # Never type in JSON Schema is represented as a schema that matches nothing
    return Schema(
        additionalArgs={'not': {}},
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.IntegerType, doc: str | None = None, *, config: Config) -> Schema:
    return IntegerType(
        minimum=arg.min if arg.inclusive_min else None,
        maximum=arg.max if arg.inclusive_max else None,
        exclusiveMinimum=arg.min if not arg.inclusive_min else None,
        exclusiveMaximum=arg.max if not arg.inclusive_max else None,
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.BytesType, doc: str | None = None, *, config: Config) -> Schema:
    return StringType(
        format='binary',
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.FloatType, doc: str | None = None, *, config: Config) -> Schema:
    return NumberType(
        minimum=arg.min if arg.inclusive_min else None,
        maximum=arg.max if arg.inclusive_max else None,
        exclusiveMinimum=arg.min if not arg.inclusive_min else None,
        exclusiveMaximum=arg.max if not arg.inclusive_max else None,
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.DecimalType, doc: str | None = None, *, config: Config) -> Schema:
    # todo: support min/max
    return Schema(
        oneOf=[
            StringType(format='decimal', config=config),
            NumberType(format='decimal', config=config),
        ],
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.BooleanType, doc: str | None = None, *, config: Config) -> Schema:
    return Boolean(config=config, description=doc, json_schema_extensions=arg.json_schema_extensions)


@to_json_schema.register
def _(arg: _type_info.UUIDType, doc: str | None = None, *, config: Config) -> Schema:
    return StringType(format='uuid', description=doc, config=config, json_schema_extensions=arg.json_schema_extensions)


@to_json_schema.register
def _(arg: _type_info.TimeType, doc: str | None = None, *, config: Config) -> Schema:
    return StringType(format='time', description=doc, config=config, json_schema_extensions=arg.json_schema_extensions)


@to_json_schema.register
def _(arg: _type_info.DateTimeType, doc: str | None = None, *, config: Config) -> Schema:
    return StringType(
        format='date-time', description=doc, config=config, json_schema_extensions=arg.json_schema_extensions
    )


@to_json_schema.register
def _(arg: _type_info.DateType, doc: str | None = None, *, config: Config) -> Schema:
    return StringType(format='date', description=doc, config=config, json_schema_extensions=arg.json_schema_extensions)


@to_json_schema.register
def _(arg: _type_info.EnumType, doc: str | None = None, *, config: Config) -> Schema:
    docs = get_attributes_doc(arg.cls)
    enum_values = [item.value for item in arg.items]
    type_ = None
    if (types := {type(item.value) for item in arg.items}) and len(types) == 1:
        type_ = {int: 'integer', str: 'string'}.get(types.pop())

    return Schema(
        type=type_,
        enum=enum_values,
        description=doc,
        config=config,
        additionalArgs={f'x-{item.value}': docs.get(item.name) for item in arg.items},
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.OptionalType, doc: str | None = None, *, config: Config) -> Schema:
    return Schema(
        anyOf=[
            Null(config=config),
            to_json_schema(arg.inner, config=config),
        ],
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.EntityType, doc: str | None = None, *, config: Config) -> Schema:
    properties: dict[str, Schema] = {}
    required: list[str] = []
    dict_flatten_additional_properties: bool | Schema | None = None

    for prop in arg.fields:
        field_type = _type_info.unwrap_post_load(prop.field_type)
        if prop.is_flattened:
            if isinstance(field_type, _type_info.EntityType):
                flattened_schema = to_json_schema(field_type, prop.doc, config=config)
                if isinstance(flattened_schema, ObjectType) and flattened_schema.properties:
                    properties.update(flattened_schema.properties)
                    if flattened_schema.required:
                        required.extend(flattened_schema.required)
            elif isinstance(field_type, _type_info.DictionaryType):
                value_type = _type_info.unwrap_post_load(field_type.value_type)
                if isinstance(value_type, _type_info.NeverType):
                    dict_flatten_additional_properties = False
                else:
                    dict_flatten_additional_properties = to_json_schema(value_type, config=config)
        else:
            properties[prop.dict_key] = to_json_schema(prop.field_type, prop.doc, config=config)
            if prop.required:
                required.append(prop.dict_key)

    return ObjectType(
        properties=properties,
        required=required or None,
        name=arg.name,
        description=arg.doc,
        config=config,
        additionalProperties=dict_flatten_additional_properties,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.TypedDictType, doc: str | None = None, *, config: Config) -> Schema:
    return ObjectType(
        properties={prop.dict_key: to_json_schema(prop.field_type, prop.doc, config=config) for prop in arg.fields},
        required=[prop.dict_key for prop in arg.fields if prop.required] or None,
        name=arg.name,
        description=arg.doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.ArrayType, doc: str | None = None, *, config: Config) -> Schema:
    schema = ArrayType(
        items=to_json_schema(arg.item_type, config=config),
        minItems=arg.min_length,
        maxItems=arg.max_length,
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )

    if arg.should_use_ref():
        return RefType(description=doc, name=arg.ref_name, definition=schema, config=config)
    return schema


@to_json_schema.register
def _(arg: _type_info.DictionaryType, doc: str | None = None, *, config: Config) -> Schema:
    return ObjectType(
        additionalProperties=to_json_schema(arg.value_type, config=config),
        propertyNames=_property_names(_type_info.unwrap_post_load(arg.key_type), config),
        minProperties=arg.min_length,
        maxProperties=arg.max_length,
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


def _property_names(key: _type_info.BaseType, config: Config) -> Schema | None:
    """What a key looks like in JSON, where it is always a string. `None` when that is not known."""
    if key.custom_encoder is not None:
        return None
    if isinstance(key, _type_info.IntegerType):
        return StringType(pattern='^-?(0|[1-9][0-9]*)$', config=config)
    if isinstance(key, (_type_info.EnumType, _type_info.LiteralType)):
        names = [_member_key(v) for v in to_json_schema(key, config=config).enum or []]
        names = list(dict.fromkeys(n for n in names if n is not None))
        return Schema(enum=names, config=config) if names else None
    if isinstance(key, _type_info.StringType):
        constrained = (key.min_length, key.max_length, key.pattern) != (None, None, None)
        return to_json_schema(key, config=config) if constrained else None
    if isinstance(key, (_type_info.UUIDType, _type_info.DateType, _type_info.DateTimeType, _type_info.TimeType)):
        return to_json_schema(key, config=config)
    return None


def _member_key(value: Any) -> str | None:
    """Same spellings as `members_key_form` in Rust; `None` for a value that cannot be a JSON key."""
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, str):
        return value
    return str(value) if isinstance(value, (int, float)) else None


@to_json_schema.register
def _(arg: _type_info.TupleType, doc: str | None = None, *, config: Config) -> Schema:
    schema = ArrayType(
        prefixItems=[to_json_schema(item, config=config) for item in arg.item_types],
        minItems=len(arg.item_types),
        maxItems=len(arg.item_types),
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )
    if arg.should_use_ref():
        return RefType(description=doc, name=arg.ref_name, definition=schema, config=config)
    return schema


@to_json_schema.register
def _(arg: _type_info.AnyType, doc: str | None = None, *, config: Config) -> Schema:
    return Schema(description=doc, config=config, json_schema_extensions=arg.json_schema_extensions)


@to_json_schema.register
def _(arg: _type_info.PostLoadType, doc: str | None = None, *, config: Config) -> Schema:
    return to_json_schema(arg.inner, doc, config=config)


@to_json_schema.register
def _(holder: _type_info.RecursionHolder, doc: str | None = None, *, config: Config) -> Schema:
    return RefType(
        description=doc, name=holder.name, config=config, json_schema_extensions=holder.json_schema_extensions
    )


@to_json_schema.register
def _(arg: _type_info.LiteralType, doc: str | None = None, *, config: Config) -> Schema:
    return Schema(
        enum=[arg.value if isinstance(arg, Enum) else arg for arg in arg.args],
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )


@to_json_schema.register
def _(arg: _type_info.UnionType, doc: str | None = None, *, config: Config) -> Schema:
    schema = Schema(
        anyOf=[to_json_schema(t, config=config) for t in arg.item_types],
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )

    if arg.should_use_ref():
        return RefType(description=doc, name=arg.ref_name, definition=schema, config=config)

    return schema


@to_json_schema.register
def _(arg: _type_info.DiscriminatedUnionType, doc: str | None = None, *, config: Config) -> Schema:
    objects = {
        name: schema
        for name, t in arg.item_types.items()
        if (schema := to_json_schema(t, config=config)) and _check_unions_schema_types(schema)
    }

    schema = DiscriminatedUnionType(
        oneOf=list(objects.values()),
        discriminator=Discriminator(
            property_name=arg.load_discriminator,
            mapping={name: val.ref for name, val in objects.items()},
        ),
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )
    if arg.should_use_ref():
        return RefType(description=doc, name=arg.ref_name, definition=schema, config=config)

    return schema


def _check_unions_schema_types(schema: Schema) -> TypeGuard[ObjectType | RefType]:
    if isinstance(schema, (ObjectType, RefType)):
        return True
    raise RuntimeError(f'Unions schema items must be ObjectType or RefType. Current: {schema}')


@to_json_schema.register
def _(arg: _type_info.CustomType, doc: str | None = None, *, config: Config) -> Schema:
    return Schema(
        additionalArgs=arg.json_schema,
        description=doc,
        config=config,
        json_schema_extensions=arg.json_schema_extensions,
    )
