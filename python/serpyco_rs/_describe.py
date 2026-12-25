import dataclasses
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum, IntEnum
from functools import cache
from typing import (
    Annotated,
    Any,
    ForwardRef,
    Generic,
    Literal,
    TypeGuard,
    TypeVar,
    cast,
    get_args,
    get_origin,
    overload,
)
from uuid import UUID

from typing_extensions import (
    Never,
    assert_never,
    evaluate_forward_ref,
    is_typeddict,
)

from ._custom_types import CustomType as CustomTypeMeta
from ._meta import Annotations, ResolverContext
from ._special_forms import is_typealiastype, is_union_type, unwrap_special_forms
from ._type_info import (
    NOT_SET,
    AnyType,
    ArrayType,
    BaseType,
    BooleanType,
    BytesType,
    ContainerBaseType,
    CustomEncoder,
    CustomType,
    DateTimeType,
    DateType,
    DecimalType,
    DictionaryType,
    DiscriminatedUnionType,
    EntityField,
    EntityType,
    EnumType,
    FloatType,
    IntegerType,
    LiteralType,
    NeverType,
    NoneType,
    OptionalType,
    PostLoadType,
    RecursionHolder,
    StringType,
    TimeType,
    TupleType,
    TypedDictType,
    UnionType,
    UUIDType,
    _NotSet,
    unwrap_post_load,
)
from ._type_utils import get_type_hints  # type: ignore[attr-defined]
from ._utils import _MergeStack, _Stack, get_attributes_doc, to_camelcase
from .metadata import (
    Alias,
    Discriminator,
    FieldFormat,
    Format,
    JsonSchemaExtension,
    KeepNone,
    Max,
    MaxLength,
    Min,
    MinLength,
    NoFormat,
    NoneAsDefaultForOptional,
    NoneFormat,
    OmitNone,
    Pattern,
    _Flatten,
    _PostLoad,
)


FrozenInstanceErrors: tuple[type[Exception], ...] = (dataclasses.FrozenInstanceError,)

try:
    import attr
    from attr.exceptions import FrozenInstanceError

    FrozenInstanceErrors += (FrozenInstanceError,)
except ImportError:  # pragma: no cover
    attr = None  # type: ignore


_NoneType = type(None)

_T = TypeVar('_T')


class _TypeResolver:
    resolver_context: _Stack[ResolverContext]
    annotations: _MergeStack[Annotations]
    custom_type_resolver: Callable[[Any], CustomTypeMeta[Any, Any] | None] | None

    def __init__(
        self,
        globals: dict[str, Any],
        custom_type_resolver: Callable[[Any], CustomTypeMeta[Any, Any] | None] | None = None,
    ):
        self.resolver_context = _Stack(ResolverContext(globals=globals))
        self.custom_type_resolver = custom_type_resolver
        self.annotations = _MergeStack(Annotations(NoFormat, KeepNone, KeepNone))
        # Every type met stays alive until the description is done: the cache keys below hold
        # its `id`, and a freed `list[str]` could hand its id to the next one written.
        self._alive: list[Any] = []

    def resolve(self, t: Any) -> BaseType:
        type_info, _ = self._resolve_with_meta(t)
        return type_info

    def _resolve_with_meta(self, t: Any) -> tuple[BaseType, Annotations]:
        t, post_load = _split_post_load(t)
        type_info, metadata = self._resolve_without_post_load(t)
        # A hook nested in an alias stays in the metadata; an outer one overrides it, as in a flat `Annotated`.
        return _with_post_load(type_info, post_load or metadata.get(_PostLoad)), metadata

    def _resolve_without_post_load(self, t: Any) -> tuple[BaseType, Annotations]:
        self._alive.append(t)
        # Compute cache key BEFORE unwrapping to handle recursive type aliases.
        # For TypeAliasType[args], use id of the TypeAliasType itself (stable across calls).
        origin = get_origin(t)
        if is_typealiastype(origin):
            cache_key_base = f'{t!r}::{id(origin)}'
        else:
            cache_key_base = f'{t!r}::{id(t)}'

        t, metadata = unwrap_special_forms(t)
        with self.annotations.merge(other=metadata):
            context = self.resolver_context.get()
            metadata = self.annotations.get()

            # A tag with a default is required in a discriminated union and optional elsewhere: such a
            # member is a type of its own, apart from the same class used outside the union.
            member_key = context.discriminator_field if context.discriminator_has_default else None
            key = f'{metadata.key}::{member_key}'
            ref = f'{cache_key_base}::{key}'
            if context.has_cached_type(ref):
                type_info = context.get_cached_type(ref)

                # for non container types avoid wrap type_info
                if type_info and not isinstance(type_info, ContainerBaseType):
                    return type_info, metadata

                if isinstance(type_info, ContainerBaseType):
                    type_info.set_usages(context.get_usage_count(ref))

                return (
                    RecursionHolder(
                        name=_generate_name(t, key),
                        state_key=ref,
                        meta=context,
                        custom_encoder=None,
                        json_schema_extensions=None,
                    ),
                    metadata,
                )

            context.cache_type(ref, None)

            if isinstance(t, ForwardRef):
                t = _evaluate_forwardref(t, self.resolver_context.get())
                post_load = metadata.get(_PostLoad)
                type_info, metadata = self._resolve_with_meta(t)
                return _with_post_load(type_info, post_load), metadata

            type_info = self._resolve_type(t, key=key)
            if metadata.get(Pattern) and not isinstance(type_info, StringType):
                raise RuntimeError(
                    f'Pattern applies only to `str`, got {t!r}. '
                    f'For optionals annotate the string: Annotated[str, Pattern(...)] | None'
                )
            if isinstance(type_info, ContainerBaseType):
                type_info.set_usages(context.get_usage_count(ref))
            context.cache_type(ref, type_info)

            return type_info, metadata

    def _resolve_type(self, t: Any, key: str) -> BaseType:
        annotations = self.annotations.get()
        custom_encoder = annotations.get(CustomEncoder)
        json_ext = annotations.get(JsonSchemaExtension)
        json_schema_extensions = json_ext.schema if json_ext else None
        name = _generate_name(t, key)

        if self.custom_type_resolver and (custom_type := self.custom_type_resolver(t)):
            if custom_encoder is None:
                custom_encoder = CustomEncoder(
                    serialize=custom_type.serialize,
                    deserialize=custom_type.deserialize,
                )
            return CustomType(
                custom_encoder=custom_encoder,
                json_schema=custom_type.get_json_schema(),
                json_schema_extensions=json_schema_extensions,
            )

        if t is Any:
            return AnyType(custom_encoder=custom_encoder, json_schema_extensions=json_schema_extensions)

        if t is Never:
            return NeverType(custom_encoder=custom_encoder, json_schema_extensions=json_schema_extensions)

        if res := self._match_simple_types(t):
            return res

        origin = get_origin(t) or t
        args = get_args(t)

        # generics types
        is_homogeneous_tuple = origin is tuple and len(args) == 2 and args[1] is Ellipsis
        if origin in {Sequence, list} or is_homogeneous_tuple:
            min_length_meta = annotations.get(MinLength)
            max_length_meta = annotations.get(MaxLength)

            return ArrayType(
                item_type=(self.resolve(args[0]) if args else AnyType(custom_encoder=None)),
                ref_name=name,
                min_length=min_length_meta.value if min_length_meta else None,
                max_length=max_length_meta.value if max_length_meta else None,
                dump_any_sequence=origin is not list,
                load_as_tuple=is_homogeneous_tuple,
                custom_encoder=custom_encoder,
                json_schema_extensions=json_schema_extensions,
            )

        if origin in {Mapping, dict}:
            min_length_meta = annotations.get(MinLength)
            max_length_meta = annotations.get(MaxLength)

            return DictionaryType(
                key_type=(self.resolve(args[0]) if args else AnyType(custom_encoder=None)),
                value_type=(self.resolve(args[1]) if args else AnyType(custom_encoder=None)),
                omit_none=annotations.get(NoneFormat, KeepNone).omit,
                min_length=min_length_meta.value if min_length_meta else None,
                max_length=max_length_meta.value if max_length_meta else None,
                dump_any_mapping=origin is Mapping,
                custom_encoder=custom_encoder,
                json_schema_extensions=json_schema_extensions,
            )

        if origin is tuple:
            if not args or Ellipsis in args:
                raise RuntimeError('Variable length tuples are not supported')
            return TupleType(
                item_types=[self.resolve(arg) for arg in args],
                ref_name=name,
                custom_encoder=custom_encoder,
                json_schema_extensions=json_schema_extensions,
            )

        if dataclasses.is_dataclass(origin) or _is_attrs(origin) or is_typeddict(origin):
            entity_type = self._describe_entity(
                t=t,
                name=name,
                custom_encoder=custom_encoder,
            )
            return entity_type

        if _is_literal_type(origin):
            if args and _is_supported_literal_args(args):
                return LiteralType(
                    args=list(args), custom_encoder=custom_encoder, json_schema_extensions=json_schema_extensions
                )
            raise RuntimeError('Supported only Literal[str | int, ...]')

        if is_union_type(origin):
            if _NoneType in args and len(args) == 2:
                new_arg = next(arg for arg in args if arg is not _NoneType)
                return OptionalType(
                    inner=self.resolve(new_arg),
                    custom_encoder=None,
                    json_schema_extensions=json_schema_extensions,
                )

            discriminator = annotations.get(Discriminator)
            if discriminator:
                args = _inline_union_aliases(args)
            if not discriminator:
                return UnionType(
                    item_types=[self.resolve(arg) for arg in args],
                    ref_name=name,
                    custom_encoder=custom_encoder,
                    json_schema_extensions=json_schema_extensions,
                )

            if not all(
                _applies_to_type_or_origin(arg, dataclasses.is_dataclass) or _applies_to_type_or_origin(arg, _is_attrs)
                for arg in args
            ):
                raise RuntimeError(f'Unions supported only for dataclasses or attrs. Provided: {t}')

            with self.resolver_context.push(
                dataclasses.replace(self.resolver_context.get(), discriminator_field=discriminator.name)
            ):
                item_types: dict[str, BaseType] = {}
                members: dict[str, Any] = {}
                for arg in args:
                    value, has_default = _get_discriminator_value(get_origin(arg) or arg, discriminator.name)
                    # A repeated value would silently shadow the earlier member on load.
                    if value in members:
                        raise RuntimeError(
                            f'Types {members[value]} and {arg} have the same discriminator value '
                            f'"{value}" for field "{discriminator.name}"'
                        )
                    members[value] = arg
                    with self.resolver_context.push(
                        dataclasses.replace(self.resolver_context.get(), discriminator_has_default=has_default)
                    ):
                        item_types[value] = self.resolve(arg)

                return DiscriminatedUnionType(
                    item_types=item_types,
                    ref_name=name,
                    dump_discriminator=discriminator.name,
                    load_discriminator=_apply_format(annotations.get(FieldFormat, NoFormat), discriminator.name),
                    custom_encoder=custom_encoder,
                    json_schema_extensions=json_schema_extensions,
                )

        if isinstance(t, TypeVar):
            raise RuntimeError(f'Unfilled TypeVar: {t}')

        raise RuntimeError(f'Unknown type {t!r}')

    def _match_simple_types(self, t: Any) -> BaseType | None:
        if not isinstance(t, type):
            return None

        annotations = self.annotations.get()
        custom_encoder = annotations.get(CustomEncoder)
        json_ext = annotations.get(JsonSchemaExtension)
        json_schema_extensions = json_ext.schema if json_ext else None

        simple_type_mapping: Mapping[type, type[BaseType]] = {
            bytes: BytesType,
            bool: BooleanType,
            date: DateType,
            time: TimeType,
            datetime: DateTimeType,
            UUID: UUIDType,
            _NoneType: NoneType,
        }

        if simple := simple_type_mapping.get(t):
            return simple(custom_encoder=custom_encoder, json_schema_extensions=json_schema_extensions)

        number_type_mapping: Mapping[type, type[IntegerType | FloatType]] = {
            int: IntegerType,
            float: FloatType,
        }

        if number_type := number_type_mapping.get(t):
            min_meta = annotations.get(Min)
            max_meta = annotations.get(Max)
            return number_type(
                min=cast(Any, min_meta.value) if min_meta else None,
                max=cast(Any, max_meta.value) if max_meta else None,
                inclusive_min=min_meta.inclusive if min_meta else True,
                inclusive_max=max_meta.inclusive if max_meta else True,
                custom_encoder=custom_encoder,
                json_schema_extensions=json_schema_extensions,
            )

        if t is Decimal:
            min_meta = annotations.get(Min)
            max_meta = annotations.get(Max)
            return DecimalType(
                min=min_meta.value if min_meta else None,
                max=max_meta.value if max_meta else None,
                inclusive_min=min_meta.inclusive if min_meta else True,
                inclusive_max=max_meta.inclusive if max_meta else True,
                custom_encoder=custom_encoder,
                json_schema_extensions=json_schema_extensions,
            )

        if t is str:
            min_length_meta = annotations.get(MinLength)
            max_length_meta = annotations.get(MaxLength)
            pattern_meta = annotations.get(Pattern)

            return StringType(
                min_length=min_length_meta.value if min_length_meta else None,
                max_length=max_length_meta.value if max_length_meta else None,
                pattern=pattern_meta.pattern if pattern_meta else None,
                custom_encoder=custom_encoder,
                json_schema_extensions=json_schema_extensions,
            )

        if issubclass(t, (Enum, IntEnum)):
            return EnumType(
                cls=t, items=list(t), custom_encoder=custom_encoder, json_schema_extensions=json_schema_extensions
            )

        return None

    def _validate_flatten_fields(self, fields: list[EntityField], t: Any) -> None:
        dict_flatten_fields = []
        struct_flatten_fields = []
        regular_field_keys = set()

        for field in fields:
            field_type = unwrap_post_load(field.field_type)
            if field.is_flattened:
                if isinstance(field_type, DictionaryType):
                    if field_type.min_length is not None or field_type.max_length is not None:
                        raise RuntimeError(
                            f"Flatten dict field '{field.name}' cannot have MinLength/MaxLength: "
                            f'it only holds the keys left over after the other fields.'
                        )
                    dict_flatten_fields.append(field)
                elif isinstance(field_type, (EntityType, TypedDictType)):
                    struct_flatten_fields.append(field)
                else:
                    raise RuntimeError(
                        f"Flatten field '{field.name}' has type '{type(field_type).__name__}' "
                        f'which cannot be flattened. Only dataclasses, TypedDict, and dict types '
                        f'can be used with Flatten annotation.'
                    )
            else:
                regular_field_keys.add(field.dict_key)

        if len(dict_flatten_fields) > 1:
            field_names = [field.name for field in dict_flatten_fields]
            raise RuntimeError(
                f'Multiple dict flatten fields are not allowed in {t!r}. '
                f'Found flatten dict fields: {field_names}. '
                f'Use only one Annotated[dict[str, Any], Flatten] field per dataclass.'
            )

        for struct_field in struct_flatten_fields:
            struct_type = cast(EntityType | TypedDictType, unwrap_post_load(struct_field.field_type))
            for nested_field in struct_type.fields:
                if nested_field.dict_key in regular_field_keys:
                    raise RuntimeError(
                        f"Field name conflict in {t!r}: '{nested_field.dict_key}' from "
                        f"flattened struct field '{struct_field.name}' conflicts with regular field. "
                        f'Use Alias annotation to rename one of the conflicting fields.'
                    )

    def _compute_used_keys(self, fields: list[EntityField]) -> set[str]:
        has_dict_flatten = any(field.is_dict_flatten for field in fields)
        if not has_dict_flatten:
            return set()

        used_keys: set[str] = set()

        for field in fields:
            struct_type = unwrap_post_load(field.field_type)
            if field.is_flattened and isinstance(struct_type, (EntityType, TypedDictType)):
                for nested_field in struct_type.fields:
                    used_keys.add(nested_field.dict_key)
            else:
                used_keys.add(field.dict_key)

        return used_keys

    def _describe_entity(
        self,
        t: Any,
        name: str,
        custom_encoder: CustomEncoder[Any, Any] | None,
    ) -> EntityType | TypedDictType:
        # PEP-484: Replace all unfilled type parameters with Any
        if get_origin(t) is None and getattr(t, '__parameters__', None):
            t = t[(Any,) * len(t.__parameters__)]

        origin = get_origin(t) or t
        docs = get_attributes_doc(t)
        types = _get_field_hints(t)

        discriminator_field = self.resolver_context.get().discriminator_field

        cls_annotations = self.annotations.get()

        with self.resolver_context.push(
            dataclasses.replace(
                self.resolver_context.get(),
                globals=_get_globals(t),
                discriminator_field=None,
                discriminator_has_default=False,
            )
        ):
            fields = []
            for field in _get_entity_fields(origin):
                type_ = types.get(field.name, field.type)

                if isinstance(type_, str):
                    type_ = ForwardRef(
                        type_,
                        module=t.__module__,
                        is_class=True,
                    )
                field_type, field_metadata = self._resolve_with_meta(type_)
                with self.annotations.merge(field_metadata) as field_annotations:
                    alias = field_annotations.get(Alias)
                    none_as_default_for_optional = field_annotations.get(NoneAsDefaultForOptional)
                    flatten = field_annotations.get(_Flatten)

                    is_discriminator_field = field.name == discriminator_field
                    required = is_discriminator_field or (
                        field.required and field.default is NOT_SET and field.default_factory is NOT_SET
                    )

                    default = field.default
                    if (
                        isinstance(unwrap_post_load(field_type), OptionalType)
                        and required
                        and none_as_default_for_optional
                        and none_as_default_for_optional.use
                    ):
                        default = None
                        required = False

                    is_flattened = flatten is not None
                    is_dict_flatten = is_flattened and isinstance(unwrap_post_load(field_type), DictionaryType)

                    fields.append(
                        EntityField(
                            name=field.name,
                            dict_key=(
                                alias.value if alias else _apply_format(cls_annotations.get(FieldFormat), field.name)
                            ),
                            doc=docs.get(field.name),
                            field_type=field_type,
                            default=default,
                            default_factory=field.default_factory,
                            is_discriminator_field=is_discriminator_field,
                            required=required,
                            is_flattened=is_flattened,
                            is_dict_flatten=is_dict_flatten,
                        )
                    )

            self._validate_flatten_fields(fields, t)
            used_keys = self._compute_used_keys(fields)

            json_ext = cls_annotations.get(JsonSchemaExtension)
            json_schema_extensions = json_ext.schema if json_ext else None

            if is_typeddict(origin):
                return TypedDictType(
                    name=name,
                    fields=fields,
                    omit_none=cls_annotations.get(NoneFormat) is OmitNone,
                    # use origin: on parameterized generics `t.__doc__` returns the
                    # `typing._GenericAlias` docstring (recent CPython patch releases, e.g. 3.13.14)
                    doc=origin.__doc__,
                    custom_encoder=custom_encoder,
                    used_keys=used_keys,
                    json_schema_extensions=json_schema_extensions,
                )

            return EntityType(
                cls=origin,
                name=name,
                fields=fields,
                omit_none=cls_annotations.get(NoneFormat) is OmitNone,
                is_frozen=_is_frozen_dataclass(origin, fields[0]) if fields else False,
                doc=_get_dataclass_doc(origin),
                custom_encoder=custom_encoder,
                used_keys=used_keys,
                json_schema_extensions=json_schema_extensions,
            )


def _split_post_load(t: Any) -> tuple[Any, _PostLoad[Any] | None]:
    """Take `post_load` off the outer `Annotated` layer, so the rest resolves (and caches) as without it."""
    if get_origin(t) is not Annotated:
        return t, None
    hooks = [m for m in t.__metadata__ if isinstance(m, _PostLoad)]
    if not hooks:
        return t, None
    rest = tuple(m for m in t.__metadata__ if not isinstance(m, _PostLoad))
    return (Annotated[(t.__origin__, *rest)] if rest else t.__origin__), hooks[-1]


def _with_post_load(type_info: BaseType, post_load: _PostLoad[Any] | None) -> BaseType:
    if post_load is None:
        return type_info
    return PostLoadType(inner=unwrap_post_load(type_info), func=post_load.func)


def describe_type(
    t: Any,
    meta: ResolverContext | None = None,
    custom_type_resolver: Callable[[Any], CustomTypeMeta[Any, Any] | None] | None = None,
) -> BaseType:
    return _TypeResolver(_get_globals(t), custom_type_resolver).resolve(t)


@dataclasses.dataclass
class _Field(Generic[_T]):
    name: str
    type: type[_T] | str | Any
    default: _T | _NotSet | None = NOT_SET
    default_factory: Callable[[], _T] | _NotSet = NOT_SET
    # A TypedDict key can be optional without a default: `load` leaves it out.
    required: bool = True


def _get_entity_fields(t: Any) -> Sequence[_Field[Any]]:
    if dataclasses.is_dataclass(t):
        return [
            _Field(
                name=f.name,
                type=f.type,
                default=(f.default if f.default is not dataclasses.MISSING else NOT_SET),
                default_factory=(f.default_factory if f.default_factory is not dataclasses.MISSING else NOT_SET),
            )
            for f in dataclasses.fields(t)
        ]
    if is_typeddict(t):
        return [
            _Field(
                name=field_name,
                type=field_type,
                required=_is_required_in_typeddict(t, field_name),
            )
            for field_name, field_type in t.__annotations__.items()
        ]
    if _is_attrs(t):
        assert attr
        return [
            _Field(
                name=f.name,
                type=f.type,
                default=(
                    f.default
                    if (
                        f.default is not attr.NOTHING and not isinstance(f.default, attr.Factory)  # type: ignore[arg-type]
                    )
                    else NOT_SET
                ),
                default_factory=(
                    f.default.factory  # pyright: ignore
                    if isinstance(f.default, attr.Factory)  # type: ignore[arg-type]
                    else NOT_SET
                ),
            )
            for f in attr.fields(t)
        ]

    raise RuntimeError(f"Unsupported type '{t}'")


@overload
def _find_metadata(annotations: Iterable[Any], type_: type[_T], default: _T) -> _T: ...


@overload
def _find_metadata(annotations: Iterable[Any], type_: type[_T], default: None = None) -> _T | None: ...


def _find_metadata(annotations: Iterable[Any], type_: type[_T], default: _T | None = None) -> _T | None:
    return next((ann for ann in annotations if isinstance(ann, type_)), default)


def _apply_format(f: FieldFormat | None, value: str) -> str:
    if not f or f.format is Format.no_format:
        return value
    if f.format is Format.camel_case:
        return to_camelcase(value)
    assert_never(f.format)


_NAME_CACHE: dict[str, int] = {}


def _generate_name(cls: Any, key: str) -> str:
    """
    Generate unique name for entity type.

    We need unique name to avoid name conflicts in generated json schema,
    when we have one entity with different Annotated metadata (like FieldFormat).
    """
    # Keyed by the type itself, not its id: `A | B` or `list[A]` is a new, equal object each time
    # it is written, and must keep its name across serializers. The repr keeps `B | A` apart.
    # Classes whose metaclass makes distinct classes compare equal are not told apart here.
    return _generate_unique_name(cls, _type_repr(cls), key)


@cache
def _generate_unique_name(cls: Any, cls_repr: str, key: str) -> str:
    name = cls_repr.removeprefix("<class '").removesuffix("'>")
    if name not in _NAME_CACHE:
        _NAME_CACHE[name] = 0
        return name

    _NAME_CACHE[name] += 1
    return f'{name}{_NAME_CACHE[name]}'


def _type_repr(t: Any) -> str:
    """Keep PEP 695 type alias names stable across supported Python versions.

    Python 3.15 qualifies aliases nested in another type with their module and
    qualname, while older versions use the short alias name.
    """
    result = repr(t)
    pending = [t]
    seen: set[int] = set()

    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))

        origin = get_origin(item)
        alias = item if is_typealiastype(item) else origin if is_typealiastype(origin) else None
        if alias is not None:
            module = getattr(alias, '__module__', None)
            qualname = getattr(alias, '__qualname__', None)
            if module and qualname:
                qualified_name = re.escape(f'{module}.{qualname}')
                result = re.sub(rf'(?<![\w.]){qualified_name}(?![\w.])', repr(alias), result)

        pending.extend(get_args(item))

    return result


def _get_globals(t: Any) -> dict[str, Any]:
    if t.__module__ in sys.modules:
        return sys.modules[t.__module__].__dict__.copy()
    return {}


def _get_field_hints(t: Any) -> dict[str, Any]:
    try:
        hints: dict[str, Any] = get_type_hints(t, include_extras=True)
    except Exception:  # pylint: disable=broad-except
        return {}
    return hints


def _evaluate_forwardref(t: ForwardRef, meta: ResolverContext) -> Any:
    return evaluate_forward_ref(t, globals=meta.globals, locals={})


def _inline_union_aliases(args: tuple[Any, ...]) -> tuple[Any, ...]:
    """Members of a union a `type` alias stands for, in place of the alias.

    `typing` flattens an old-style alias (`A[T] | B` with a `TypeVar`) into the outer union itself,
    but a generic PEP 695 alias stays one member, `AorB[int]` (#354).
    """
    members: dict[Any, None] = {}
    for arg in args:
        value, metadata = unwrap_special_forms(arg)
        if value is not arg and metadata == Annotations() and is_union_type(get_origin(value)):
            members.update(dict.fromkeys(_inline_union_aliases(get_args(value))))
        else:
            members[arg] = None
    return tuple(members)


def _get_discriminator_value(t: Any, name: str) -> tuple[str, bool]:
    """The member's tag value, and whether its field has a default."""
    fields = attr.fields(t) if attr and _is_attrs(t) else dataclasses.fields(t)
    for field in fields:
        if field.name == name:
            type_ = field.type
            if isinstance(type_, str):
                type_ = _get_field_hints(t).get(name, type_)
            if isinstance(type_, str):
                forward_ref = ForwardRef(type_, module=t.__module__, is_class=True)
                type_ = evaluate_forward_ref(forward_ref, globals=_get_globals(t), locals={})
            if _is_literal_type(type_):
                args = get_args(type_)
                if len(args) != 1:
                    raise RuntimeError(
                        f'Type {t} has invalid discriminator field "{name}". '
                        f'Discriminator supports only Literal[...] with one argument.'
                    )
                arg = args[0]

                if isinstance(arg, Enum):
                    arg = arg.value

                if isinstance(arg, str):
                    return arg, _field_has_default(field)

            raise RuntimeError(
                f'Type {t} has invalid discriminator field "{name}" with type "{type_!r}". '
                f'Discriminator supports Literal[<str>], Literal[Enum] with str values.'
            )
    raise RuntimeError(f'Type {t} does not have discriminator field "{name}"')


def _field_has_default(field: Any) -> bool:
    if attr and isinstance(field, attr.Attribute):
        return field.default is not attr.NOTHING
    return field.default is not dataclasses.MISSING or field.default_factory is not dataclasses.MISSING


def _is_str_literal(t: Any) -> bool:
    if _is_literal_type(t):
        args = get_args(t)
        if args and all(isinstance(arg, str) for arg in args):
            return True
    return False


def _is_literal_type(t: Any) -> bool:
    return t is Literal or get_origin(t) is Literal


def _is_attrs(t: Any) -> bool:
    return attr is not None and attr.has(t)


def _is_required_in_typeddict(t: Any, key: str) -> bool:
    if is_typeddict(t):
        if t.__total__:
            return key not in t.__optional_keys__
        return key in t.__required_keys__
    raise RuntimeError(f'Expected TypedDict, got "{t!r}"')


def _get_dataclass_doc(cls: Any) -> str | None:
    """Dataclass has automatically generated docstring, which is not very useful."""
    doc: str = cls.__doc__
    if doc is None or doc.startswith(f'{cls.__name__}('):
        return None
    return doc


def _is_frozen_dataclass(cls: Any, field: EntityField) -> bool:
    try:
        obj = object.__new__(cls)
        setattr(obj, field.name, None)
    except FrozenInstanceErrors:
        return True
    else:
        return False


def _is_supported_literal_args(args: Sequence[Any]) -> TypeGuard[list[str | int | Enum]]:
    return all(isinstance(arg, (str, int, Enum)) for arg in args)


def _applies_to_type_or_origin(t: Any, predicate: Callable[[Any], bool]) -> bool:
    if predicate(t):
        return True
    if hasattr(t, '__origin__'):
        return predicate(t.__origin__)
    return False
