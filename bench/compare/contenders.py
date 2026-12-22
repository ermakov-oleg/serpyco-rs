"""Every library loading and dumping one model, a dataclass from `bench/scenarios`.

A library that has classes of its own (or its own way to spell an alias) gets them derived from the
dataclass, field by field, so all of them parse the same document into the same fields. Each maker returns the library's
`load` and `dump` on the dict path; the `*_JSON` and `*_MSGPACK` ones go to and from bytes.
"""

import dataclasses
import enum
import types
from collections.abc import Callable
from typing import Annotated, Any, NamedTuple, Union, get_args, get_origin, get_type_hints

import marshmallow
import marshmallow_dataclass
import msgspec
import orjson
import ormsgpack
import pydantic
import serpyco
from mashumaro import DataClassDictMixin, field_options
from mashumaro.codecs import BasicDecoder, BasicEncoder
from mashumaro.config import BaseConfig
from serpyco_rs import JSON, MSGPACK, Codec, Serializer
from serpyco_rs.metadata import Alias


class Contender(NamedTuple):
    load: Callable[[Any], Any]
    dump: Callable[[Any], Any]


class Field(NamedTuple):
    name: str
    type: Any
    alias: str | None
    default: dict[str, Any]  # `default` or `default_factory`, as every library's field() takes them


def derive(t: Any, make: Callable[[str, list[Field]], type], seen: dict[type, type] | None = None) -> Any:
    """`t` with every dataclass in it rebuilt by `make`."""
    seen = {} if seen is None else seen
    origin, args = get_origin(t), get_args(t)
    if origin is Annotated:
        return derive(args[0], make, seen)
    if origin in (Union, types.UnionType):
        return Union[tuple(derive(a, make, seen) for a in args)]
    if origin in (list, dict):
        return origin[tuple(derive(a, make, seen) for a in args)]
    if not dataclasses.is_dataclass(t):
        return t
    if t not in seen:
        hints = get_type_hints(t, include_extras=True)
        fields = []
        for f in dataclasses.fields(t):
            hint = hints[f.name]
            alias = next((m.value for m in getattr(hint, '__metadata__', ()) if isinstance(m, Alias)), None)
            default = {k: v for k in ('default', 'default_factory') if (v := getattr(f, k)) is not dataclasses.MISSING}
            fields.append(Field(f.name, derive(hint, make, seen), alias, default))
        seen[t] = make(t.__name__, fields)
    return seen[t]


def _dataclass(metadata: Callable[[Field], dict], bases: tuple[type, ...] = ()) -> Callable[[str, list[Field]], type]:
    def make(name: str, fields: list[Field]) -> type:
        # Required fields first instead of `kw_only`, which costs mashumaro up to a third of its load time.
        fields = sorted(fields, key=lambda f: bool(f.default))
        specs = [(f.name, f.type, dataclasses.field(metadata=metadata(f), **f.default)) for f in fields]
        return dataclasses.make_dataclass(name, specs, bases=bases)

    return make


def _slots_dataclass(name: str, fields: list[Field]) -> type:
    specs = [(f.alias or f.name, f.type, dataclasses.field(**f.default)) for f in fields]
    return dataclasses.make_dataclass(name, specs, kw_only=True, slots=True)


def _struct(name: str, fields: list[Field]) -> type:
    specs = [(f.name, f.type, msgspec.field(name=f.alias, **f.default)) for f in fields]
    return msgspec.defstruct(name, specs, kw_only=True)


def _pydantic_model(name: str, fields: list[Field]) -> type:
    config = pydantic.ConfigDict(serialize_by_alias=True)
    specs = {f.name: (f.type, pydantic.Field(alias=f.alias, **f.default)) for f in fields}
    return pydantic.create_model(name, __config__=config, **specs)


class _MashumaroModel(DataClassDictMixin):
    class Config(BaseConfig):
        serialize_by_alias = True


class _MarshmallowSchema(marshmallow.Schema):
    class Meta:
        unknown = marshmallow.EXCLUDE


def _has_enum(t: Any) -> bool:
    return (isinstance(t, type) and issubclass(t, enum.Enum)) or any(map(_has_enum, get_args(t)))


def _marshmallow_metadata(f: Field) -> dict[str, Any]:
    return ({'data_key': f.alias} if f.alias else {}) | ({'by_value': True} if _has_enum(f.type) else {})


def _item(t: Any) -> tuple[Any, bool]:
    """The class of a `list[class]` root and True, for the libraries that take `many` instead."""
    return (get_args(t)[0], True) if get_origin(t) is list else (t, False)


def serpyco_rs(root: Any, codec: Codec | None = None) -> Contender:
    serializer = Serializer(root) if codec is None else Serializer(root, codec=codec)
    return Contender(serializer.load, serializer.dump)


def msgspec_struct(root: Any) -> Contender:
    model = derive(root, _struct)
    return Contender(lambda data: msgspec.convert(data, model), msgspec.to_builtins)


def msgspec_dataclass(root: Any) -> Contender:
    # msgspec has no aliases for a dataclass, so the field takes the name in the document. Without slots
    # it leaves a field missing from the document unset, and then skips it on dump.
    model = derive(root, _slots_dataclass)
    return Contender(lambda data: msgspec.convert(data, model), msgspec.to_builtins)


def pydantic_model(root: Any) -> Contender:
    adapter = pydantic.TypeAdapter(derive(root, _pydantic_model))
    # `mode='json'` turns dates and enums into strings, as every other library does here.
    return Contender(adapter.validate_python, lambda obj: adapter.dump_python(obj, mode='json'))


def mashumaro(root: Any) -> Contender:
    make = _dataclass(lambda f: field_options(alias=f.alias) if f.alias else {}, (_MashumaroModel,))
    model = derive(root, make)
    return Contender(BasicDecoder(model).decode, BasicEncoder(model).encode)


def serpyco_old(root: Any) -> Contender:
    model, many = _item(derive(root, _dataclass(lambda f: {'serpyco': serpyco.FieldHints(dict_key=f.alias)})))
    serializer = serpyco.Serializer(model)
    return Contender(
        lambda data: serializer.load(data, many=many, validate=True), lambda obj: serializer.dump(obj, many=many)
    )


def marshmallow_schema(root: Any) -> Contender:
    model, many = _item(derive(root, _dataclass(_marshmallow_metadata)))
    schema = marshmallow_dataclass.class_schema(model, base_schema=_MarshmallowSchema)(many=many)
    return Contender(schema.load, schema.dump)


def _msgspec_json(root: Any) -> Contender:
    return Contender(msgspec.json.Decoder(derive(root, _struct)).decode, msgspec.json.Encoder().encode)


def _msgspec_msgpack(root: Any) -> Contender:
    return Contender(msgspec.msgpack.Decoder(derive(root, _struct)).decode, msgspec.msgpack.Encoder().encode)


def _pydantic_json(root: Any) -> Contender:
    adapter = pydantic.TypeAdapter(derive(root, _pydantic_model))
    return Contender(adapter.validate_json, adapter.dump_json)


def _through(make: Callable[[Any], Contender], loads: Callable, dumps: Callable) -> Callable[[Any], Contender]:
    """A dict-path library with a separate parser and encoder around it."""

    def build(root: Any) -> Contender:
        load, dump = make(root)
        return Contender(lambda data: load(loads(data)), lambda obj: dumps(dump(obj)))

    return build


DICT = {
    'serpyco_rs': serpyco_rs,
    'serpyco': serpyco_old,
    'pydantic': pydantic_model,
    'marshmallow': marshmallow_schema,
    'mashumaro': mashumaro,
    'msgspec_struct': msgspec_struct,
    'msgspec_dataclass': msgspec_dataclass,
}
JSON_BYTES = {
    'serpyco_rs_codec': lambda root: serpyco_rs(root, JSON),
    'serpyco_rs+orjson': _through(serpyco_rs, orjson.loads, orjson.dumps),
    'msgspec': _msgspec_json,
    'pydantic': _pydantic_json,
    'mashumaro+orjson': _through(mashumaro, orjson.loads, orjson.dumps),
}
MSGPACK_BYTES = {
    'serpyco_rs_codec_msgpack': lambda root: serpyco_rs(root, MSGPACK),
    'serpyco_rs+ormsgpack': _through(serpyco_rs, ormsgpack.unpackb, ormsgpack.packb),
    'msgspec_msgpack': _msgspec_msgpack,
    'mashumaro+ormsgpack': _through(mashumaro, ormsgpack.unpackb, ormsgpack.packb),
}
