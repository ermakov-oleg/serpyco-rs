import datetime
import enum
from decimal import Decimal
from dataclasses import dataclass
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import Annotated, Any, Generic, Literal, Optional, TypedDict, TypeVar, Union

from typing_extensions import Never
from uuid import UUID

import pytest

from serpyco_rs import JSON, MSGPACK, SchemaValidationError, Serializer, ValidationError
from serpyco_rs.metadata import Discriminator, MinLength, deserialize_with, post_load, serialize_with
from serpyco_rs._impl import ErrorItem

from tests._codecs import as_python, parametrize_codec_or_dict


T = TypeVar('T')


def test_dump_union_time_or_date_picks_right_encoder():
    @dataclass
    class Foo:
        val: Union[datetime.time, datetime.date]

    s = Serializer(Foo)
    result = s.dump(Foo(val=datetime.date(2024, 1, 1)))
    assert result['val'] == '2024-01-01'

    result = s.dump(Foo(val=datetime.time(10, 30)))
    assert result['val'].startswith('10:30')


def test_dump_union_of_dataclasses_skips_non_matching_member():
    # Regression: a missing attribute on the tried member is a type mismatch (try the
    # next member), not a hard AttributeError that aborts the whole union dump.
    @dataclass
    class A:
        a: int

    @dataclass
    class B:
        b: str

    @dataclass
    class Wrap:
        val: Union[A, B]

    s = Serializer(Wrap)
    assert s.dump(Wrap(val=A(a=1))) == {'val': {'a': 1}}
    assert s.dump(Wrap(val=B(b='x'))) == {'val': {'b': 'x'}}


@dataclass
class Attach:
    id: Optional[int] = None
    is_main: Optional[bool] = None


@dataclass
class Create:
    name: Optional[str] = None


@dataclass
class AttachFirst:
    contacts: Optional[list[Union[Attach, Create]]] = None


@dataclass
class CreateFirst:
    contacts: Optional[list[Union[Create, Attach]]] = None


class TdA(TypedDict):
    a: int


class TdB(TypedDict):
    b: str


class SharedA(TypedDict):
    shared: int
    only_a: int


class SharedB(TypedDict):
    shared: int
    only_b: str


@parametrize_codec_or_dict
@pytest.mark.parametrize('model', [AttachFirst, CreateFirst], ids=['attach-first', 'create-first'])
def test_dump_list_of_union_of_dataclasses_dispatches_by_runtime_type(codec, model):
    # Regression (1.21.0): dumping a list[Attach | Create] always went through the
    # first member's encoder, so a Create raised AttributeError: no attribute 'id'.
    s = Serializer(model, codec=codec)
    dumped = s.dump(model(contacts=[Attach(id=1), Create(name='x')]))
    assert as_python(codec, dumped) == {'contacts': [{'id': 1, 'is_main': None}, {'name': 'x'}]}


@parametrize_codec_or_dict
@pytest.mark.parametrize('value', [{'a': 1}, {'b': 'x'}], ids=['first-member', 'second-member'])
def test_dump_union_of_typed_dicts_skips_member_with_missing_required_key(codec, value):
    # Regression: a missing required key on the tried TypedDict member is a type
    # mismatch (try the next member), not a hard ValidationError that aborts the dump.
    s = Serializer(Union[TdA, TdB], codec=codec)
    assert as_python(codec, s.dump(value)) == value


@parametrize_codec_or_dict
def test_dump_union_of_typed_dicts_rolls_back_partially_written_member(codec):
    # The mismatch surfaces only on the member's second key, so `shared` is already in
    # the codec's buffer — under a map header msgpack has to backpatch — by the time the
    # member is abandoned. Nothing of the skipped attempt may survive in the output.
    s = Serializer(list[Union[SharedA, SharedB]], codec=codec)
    value = [{'shared': 1, 'only_a': 2}, {'shared': 3, 'only_b': 'x'}]
    assert as_python(codec, s.dump(value)) == value


@parametrize_codec_or_dict
def test_dump_typed_dict_missing_required_key_outside_union_reports_schema_error(codec):
    # With no union to absorb it the mismatch still surfaces, now as
    # SchemaValidationError. It subclasses ValidationError, so `except` clauses written
    # against the ValidationError this used to raise keep catching it.
    s = Serializer(TdA, codec=codec)
    with pytest.raises(SchemaValidationError) as exc:
        s.dump({})
    assert isinstance(exc.value, ValidationError)
    assert exc.value.errors == [ErrorItem(message='data dictionary is missing required parameter a', instance_path='')]


# Issue #321: untagged unions pick a member by the value's type, the same way on the dict
# path and every codec. Scalar members used to pass any value through on the dict path, and
# a field-less dataclass took any value on both paths.


@dataclass
class Label:
    name: str


@dataclass
class Empty:
    pass


@dataclass
class LabelChild(Label):
    pass


@dataclass
class Generic1(Generic[T]):
    v: T


@dataclass
class Old:
    value: str


@dataclass
class New:
    value: datetime.datetime


@dataclass
class Tag:
    name: str


@dataclass
class Node:
    name: str
    next: Union[str, 'Node', None] = None


class Level(enum.IntEnum):
    low = 1


class Color(enum.Enum):
    red = 'red'


class LabelDict(TypedDict):
    name: str


UTC_NOON = datetime.datetime(2026, 1, 1, 12, tzinfo=datetime.timezone.utc)


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('tp', 'value', 'expected'),
    [
        pytest.param(Union[str, Label], Label('x'), {'name': 'x'}, id='str-first-takes-entity'),
        pytest.param(Union[str, Label], 'x', 'x', id='str-first-takes-str'),
        pytest.param(Union[int, datetime.datetime], UTC_NOON, '2026-01-01T12:00:00Z', id='int-first-takes-datetime'),
        pytest.param(Union[float, Label], Label('x'), {'name': 'x'}, id='float-first-takes-entity'),
        pytest.param(Union[float, Label], 1, 1, id='float-takes-int'),
        pytest.param(Union[bool, Label], Label('x'), {'name': 'x'}, id='bool-first-takes-entity'),
        pytest.param(Union[bytes, Label], Label('x'), {'name': 'x'}, id='bytes-first-takes-entity'),
        pytest.param(Union[None, str, Label], Label('x'), {'name': 'x'}, id='none-member-first-takes-entity'),
        pytest.param(Union[Annotated[str, MinLength(1)], Label], Label('x'), {'name': 'x'}, id='constrained-str-first'),
        pytest.param(Union[bool, int], 1, 1, id='bool-first-int-value'),
        pytest.param(Union[bool, int], True, True, id='bool-first-bool-value'),
        pytest.param(Union[int, bool], True, True, id='int-first-bool-value'),
        pytest.param(Union[int, Label], Level.low, 1, id='int-takes-int-enum'),
        pytest.param(Union[Label, Empty, None], None, None, id='fieldless-entity-skips-none'),
        pytest.param(Union[Label, Empty, None], Empty(), {}, id='fieldless-entity-takes-own'),
        pytest.param(Union[Empty, Label], Label('x'), {'name': 'x'}, id='fieldless-entity-skips-other-entity'),
        pytest.param(Union[Old, New], New(UTC_NOON), {'value': '2026-01-01T12:00:00Z'}, id='same-field-names'),
        pytest.param(Union[str, Label], LabelChild('x'), {'name': 'x'}, id='entity-subclass'),
        pytest.param(Union[str, Generic1[int]], Generic1(1), {'v': 1}, id='generic-entity'),
        pytest.param(Union[str, LabelDict], {'name': 'x'}, {'name': 'x'}, id='typed-dict'),
        pytest.param(Union[Literal['a'], Label], Label('x'), {'name': 'x'}, id='literal-first'),
        pytest.param(Union[Color, Label], Label('x'), {'name': 'x'}, id='enum-first'),
        pytest.param(Union[Decimal, Label], Label('x'), {'name': 'x'}, id='decimal-first-takes-entity'),
        pytest.param(Union[Decimal, Label], Decimal('1.5'), '1.5', id='decimal-first-takes-decimal'),
        pytest.param(Union[Decimal, Label], 2, '2', id='decimal-first-takes-int'),
        pytest.param(Union[Decimal, list[int]], [1], [1], id='decimal-first-takes-list'),
        pytest.param(Union[Decimal, bool], True, True, id='decimal-first-skips-bool'),
        pytest.param(Union[UUID, Label], Label('x'), {'name': 'x'}, id='uuid-first-takes-entity'),
        pytest.param(Union[list[Decimal], Label], Label('x'), {'name': 'x'}, id='decimal-list-first-takes-entity'),
        pytest.param(Union[UUID, Label], UUID(int=1), str(UUID(int=1)), id='uuid-first-takes-uuid'),
        pytest.param(Optional[Union[str, Label]], Label('x'), {'name': 'x'}, id='optional'),
        pytest.param(list[Union[str, Label]], ['a', Label('x')], ['a', {'name': 'x'}], id='in-list'),
        pytest.param(dict[str, Union[int, Label]], {'k': Label('x')}, {'k': {'name': 'x'}}, id='in-dict'),
        pytest.param(
            Node,
            Node('a', Node('b', 'ref')),
            {'name': 'a', 'next': {'name': 'b', 'next': 'ref'}},
            id='recursive-entity',
        ),
    ],
)
def test_dump_untagged_union_picks_member_by_type(codec, tp, value, expected):
    assert as_python(codec, Serializer(tp, codec=codec).dump(value)) == expected


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('tp', 'value'),
    [
        pytest.param(Union[int, str], 1.5, id='scalar'),
        pytest.param(Union[int, str], True, id='bool-not-int'),
        pytest.param(Union[str, Label], Tag('x'), id='look-alike-entity'),
    ],
)
def test_dump_untagged_union_rejects_value_no_member_takes(codec, tp, value):
    with pytest.raises(SchemaValidationError) as exc:
        Serializer(tp, codec=codec).dump(value)
    assert len(exc.value.errors) == 1
    assert 'is not of type' in exc.value.errors[0].message


@parametrize_codec_or_dict
def test_dump_untagged_union_custom_serializer_member_is_tried(codec):
    # A member with a user dump callback is not type-guarded: the callback decides.
    s = Serializer(Union[Annotated[Label, serialize_with(lambda v: v.upper())], int], codec=codec)
    assert as_python(codec, s.dump('x')) == 'X'


@pytest.mark.parametrize('codec', [JSON, MSGPACK])
@pytest.mark.parametrize('tp', [Decimal, UUID])
def test_codec_dump_rejects_value_decimal_and_uuid_do_not_load(codec, tp):
    # The codec dump checks scalar types; these used to write any value's `str()` (#333).
    with pytest.raises(SchemaValidationError):
        Serializer(list[tp], codec=codec).dump([Label('x')])


@parametrize_codec_or_dict
def test_decimal_or_bool_round_trips_bool(codec):
    s = Serializer(Union[Decimal, bool], codec=codec)
    assert s.load(s.dump(True)) is True


# Issue #332: members that take the same outer type are told apart by their inner types.


class IntDict(TypedDict):
    v: int


class LabelValueDict(TypedDict):
    v: Label


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('tp', 'value', 'expected'),
    [
        pytest.param(Union[list[str], list[Label]], [Label('x')], [{'name': 'x'}], id='list'),
        pytest.param(Union[list[str], list[Label]], ['x'], ['x'], id='list-first'),
        pytest.param(Union[dict[str, int], dict[str, Label]], {'a': Label('x')}, {'a': {'name': 'x'}}, id='dict'),
        pytest.param(Union[Generic1[int], Generic1[Label]], Generic1(Label('x')), {'v': {'name': 'x'}}, id='generic'),
        pytest.param(Union[IntDict, LabelValueDict], {'v': Label('x')}, {'v': {'name': 'x'}}, id='typed-dict'),
        pytest.param(Union[list[Tag], list[Label]], [Label('x')], [{'name': 'x'}], id='look-alike-entities'),
        pytest.param(Union[list[Union[int, str]], list[Label]], [Label('x')], [{'name': 'x'}], id='nested-union'),
        pytest.param(Union[list[Decimal], list[Label]], [Label('x')], [{'name': 'x'}], id='decimal-items'),
    ],
)
def test_dump_untagged_union_picks_member_by_inner_types(codec, tp, value, expected):
    assert as_python(codec, Serializer(tp, codec=codec).dump(value)) == expected


@parametrize_codec_or_dict
def test_dump_untagged_union_without_a_full_match_rejects_wrong_scalars(codec):
    # Scalars stay checked when the members are retried, as the codec always checks them.
    with pytest.raises(SchemaValidationError):
        Serializer(Union[list[str], list[Label]], codec=codec).dump([1])


@parametrize_codec_or_dict
@pytest.mark.parametrize('first', [list[str], list[Decimal]], ids=['str', 'decimal'])
def test_dump_untagged_union_retry_takes_duck_typed_entity_on_both_paths(codec, first):
    s = Serializer(Union[first, list[Label]], codec=codec)
    assert as_python(codec, s.dump([Tag('x')])) == [{'name': 'x'}]


def test_dump_untagged_union_strict_pick_runs_custom_member_callbacks():
    s = Serializer(Union[list[Annotated[str, serialize_with(str.upper)]], list[Label]])
    assert s.dump(['x']) == ['X']
    assert s.dump([Label('x')]) == [{'name': 'x'}]


_rejected: list[Any] = []


def _reject(value: Any) -> Any:
    _rejected.append(value)
    raise ValueError('no')


@dataclass
class Nested:
    item: Union[list['Nested'], dict[str, Annotated[int, serialize_with(_reject)]]]


def test_dump_untagged_union_strict_try_runs_a_rejecting_callback_once():
    # Only refusals by the strict check are retried; nested unions add no tries of their own.
    value = Nested({'k': 1})
    for _ in range(7):
        value = Nested([value])
    _rejected.clear()
    with pytest.raises(Exception, match='no'):
        Serializer(Nested).dump(value)
    assert _rejected == [1]


@parametrize_codec_or_dict
def test_dump_untagged_union_keeps_duck_typed_entities_without_a_full_match(codec):
    # Nothing takes `[Tag]` all the way down; the members that took the outer type are retried
    # without the inner checks, so this dumps as before #332.
    s = Serializer(Union[list[Label], dict[str, int]], codec=codec)
    assert as_python(codec, s.dump([Tag('x')])) == [{'name': 'x'}]


@parametrize_codec_or_dict
def test_dump_untagged_union_of_decimal_and_bool_lists(codec):
    s = Serializer(Union[list[Decimal], list[bool]], codec=codec)
    assert as_python(codec, s.dump([True])) == [True]


@dataclass
class XA:
    x: int


@dataclass
class XB:
    x: int


def test_dump_untagged_union_does_not_retry_a_mismatch_a_nested_union_handled():
    # The inner union refuses XA, then takes XB: the callback's error after it is no strict refusal.
    calls = []

    def flaky(value):
        calls.append(value)
        if len(calls) == 1:
            raise ValueError('first call')
        return value

    tp = Union[tuple[Union[list[XA], list[XB]], Annotated[int, serialize_with(flaky)]], dict[str, int]]
    with pytest.raises(SchemaValidationError):
        Serializer(tp).dump(([XB(4)], 1))
    assert calls == [1]


@dataclass
class XY:
    x: int
    y: int


@parametrize_codec_or_dict
def test_dump_untagged_union_retry_keeps_nested_strict_pick(codec):
    # The outer value matches no member (`Tag` for `Label`); the nested union still picks XY, not XA.
    tp = Union[tuple[Union[list[XA], list[XY]], Label], dict[str, int]]
    assert as_python(codec, Serializer(tp, codec=codec).dump(([XY(4, 5)], Tag('x')))) == [
        [{'x': 4, 'y': 5}],
        {'name': 'x'},
    ]


@dataclass
class GTree(Generic[T]):
    v: T
    kids: list['GTree[T]']


class XADict(TypedDict):
    v: XA


class XYDict(TypedDict):
    v: XY


def _same(value: Any) -> Any:
    return value


@dataclass
class Box(Generic[T]):
    kind: Literal['box']
    v: T


@dataclass
class Other:
    kind: Literal['other']


def _tagged(t: Any) -> Any:
    return Annotated[Union[Box[t], Other], Discriminator('kind')]


# A layer between the union and the leaf that tells its members apart, as (annotation, value, dumped).
_LAYERS = {
    'list': (lambda t: list[t], lambda v: [v], lambda e: [e]),
    'optional': (lambda t: list[Optional[t]], lambda v: [v], lambda e: [e]),
    'dict-value': (lambda t: dict[str, t], lambda v: {'a': v}, lambda e: {'a': e}),
    'tuple': (lambda t: tuple[t, int], lambda v: (v, 1), lambda e: [e, 1]),
    'var-tuple': (lambda t: tuple[t, ...], lambda v: (v,), lambda e: [e]),
    'var-tuple-of-list': (lambda t: tuple[t, ...], lambda v: [v], lambda e: [e]),
    'sequence-of-tuple': (lambda t: Sequence[t], lambda v: (v,), lambda e: [e]),
    'sequence-of-list': (lambda t: Sequence[t], lambda v: [v], lambda e: [e]),
    'sequence-of-deque': (lambda t: Sequence[t], lambda v: deque([v]), lambda e: [e]),
    'mapping-of-dict': (lambda t: Mapping[str, t], lambda v: {'a': v}, lambda e: {'a': e}),
    'mapping-of-proxy': (lambda t: Mapping[str, t], lambda v: MappingProxyType({'a': v}), lambda e: {'a': e}),
    'constrained': (lambda t: Annotated[list[t], MinLength(1)], lambda v: [v], lambda e: [e]),
    'post-load': (lambda t: list[Annotated[t, post_load(_same)]], lambda v: [v], lambda e: [e]),
    'deserialize-only': (lambda t: list[Annotated[t, deserialize_with(_same)]], lambda v: [v], lambda e: [e]),
    'generic': (lambda t: Generic1[t], lambda v: Generic1(v), lambda e: {'v': e}),
    'discriminated': (
        lambda t: list[_tagged(t)],
        lambda v: [Box('box', v)],
        lambda e: [{'kind': 'box', 'v': e}],
    ),
    'recursive': (
        lambda t: GTree[Optional[t]],
        lambda v: GTree(None, [GTree(v, [])]),
        lambda e: {'v': None, 'kids': [{'v': e, 'kids': []}]},
    ),
}

# Member leaves, the second taking the value: a scalar against an entity, and look-alike entities
# whose dumps differ, so both the scalar and the entity strict checks are covered.
_LEAVES = {
    'str-label': (str, Label, Label('x'), {'name': 'x'}),
    'xa-xy': (XA, XY, XY(4, 5), {'x': 4, 'y': 5}),
}


@parametrize_codec_or_dict
@pytest.mark.parametrize('leaves', _LEAVES.values(), ids=_LEAVES.keys())
@pytest.mark.parametrize('layer', _LAYERS.values(), ids=_LAYERS.keys())
def test_dump_untagged_union_picks_member_by_a_leaf_behind_each_layer(codec, layer, leaves):
    wrap, make, dumped = layer
    first, second, value, expected = leaves
    tp = Union[wrap(first), wrap(second)]
    assert as_python(codec, Serializer(tp, codec=codec).dump(make(value))) == dumped(expected)


@parametrize_codec_or_dict
def test_dump_untagged_union_picks_typed_dict_by_entity_value(codec):
    s = Serializer(Union[XADict, XYDict], codec=codec)
    assert as_python(codec, s.dump({'v': XY(4, 5)})) == {'v': {'x': 4, 'y': 5}}


@dataclass
class GTupleTree(Generic[T]):
    v: T
    kids: tuple['GTupleTree[T]', ...]


class CountingTree(GTree):
    @property
    def kids(self) -> Any:
        self.reads.append(1)
        return self.items


class CountingTupleTree(GTupleTree):
    @property
    def kids(self) -> Any:
        self.reads.append(1)
        return self.items


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('tree_type', 'counting', 'kids'),
    [(GTree, CountingTree, list), (GTupleTree, CountingTupleTree, tuple)],
    ids=['list', 'tuple'],
)
def test_dump_untagged_union_ends_cyclic_value_in_recursion_error_after_few_reads(codec, tree_type, counting, kids):
    # A match that reaches the depth limit unwinds at once instead of walking every sibling.
    tree = counting.__new__(counting)
    tree.v, tree.reads = None, []
    tree.items = kids([tree, tree])
    s = Serializer(Union[tree_type[Optional[int]], tree_type[Optional[Label]]], codec=codec, max_recursion_depth=48)
    with pytest.raises(RecursionError):
        s.dump(tree)
    assert len(tree.reads) < 8 * 48


class SelfNested(TypedDict):
    kind: Literal['a']
    child: Optional['SelfNested']


class LeafNode(TypedDict):
    kind: Literal['b']
    child: None


class LeafNested(TypedDict):
    kind: Literal['a']
    child: LeafNode


_shrinking: list[Any] = []


class Shrinker:
    @property
    def x(self) -> int:
        _shrinking.clear()
        return 1

    y = 2


@parametrize_codec_or_dict
def test_dump_untagged_union_match_of_a_list_a_property_shrinks_raises(codec):
    # Duck-typed items are matched by reading their attributes, which may run user code (#345).
    _shrinking[:] = [Shrinker(), Shrinker()]
    with pytest.raises(RuntimeError, match='changed size'):
        Serializer(Union[list[XA], list[XY]], codec=codec).dump(_shrinking)


def test_dump_untagged_union_does_not_retry_a_member_whose_callback_failed():
    calls = []

    def upper(value):
        calls.append(value)
        return value.upper()

    s = Serializer(Union[list[Annotated[str, serialize_with(upper)]], list[str], list[Label]])
    assert s.dump([Label('x')]) == [{'name': 'x'}]
    assert calls == [Label('x')]


@dataclass
class BoxLike:
    kind: str
    v: int


@parametrize_codec_or_dict
def test_dump_untagged_union_takes_duck_typed_variant_of_a_discriminated_union(codec):
    s = Serializer(Union[list[_tagged(int)], list[int]], codec=codec)
    assert as_python(codec, s.dump([BoxLike('box', 4)])) == [{'kind': 'box', 'v': 4}]


@dataclass
class DeepBase:
    x: int


@dataclass
class DeepNode(DeepBase):
    child: Optional['DeepNode'] = None


class KindA(TypedDict):
    kind: Literal['a']
    payload: DeepNode


class PayloadFirstA(TypedDict):
    payload: DeepNode
    kind: Literal['a']


class KindB(TypedDict):
    kind: Literal['b']
    payload: DeepBase


@parametrize_codec_or_dict
def test_dump_untagged_union_match_does_not_fail_on_a_deep_unpicked_member(codec):
    # The literal rules out the first member before its payload reaches the depth limit.
    value = {'kind': 'b', 'payload': DeepNode(1, DeepNode(2, DeepNode(3, DeepNode(4))))}
    s = Serializer(Union[KindA, KindB], codec=codec, max_recursion_depth=4)
    assert as_python(codec, s.dump(value)) == {'kind': 'b', 'payload': {'x': 1}}


class RaisingSubclassCheck(type):
    def __subclasscheck__(cls, subclass: type) -> bool:
        raise RuntimeError('no')


@dataclass
class WithHookedMeta(metaclass=RaisingSubclassCheck):
    x: int


def test_union_of_entities_does_not_run_metaclass_subclass_hook():
    assert Serializer(Union[WithHookedMeta, XA]).dump(XA(1)) == {'x': 1}


class KeepsXY(TypedDict):
    payload: Union[SelfNested, LeafNested]
    keep: XY


class KeepsXA(TypedDict):
    payload: LeafNested
    keep: XA


@dataclass
class FanNode(Generic[T]):
    kids: list[Union['FanNode[int]', 'FanNode[str]']]
    v: T


class CountingFanNode(FanNode):
    @property
    def kids(self) -> Any:
        self.reads.append(1)
        return self.items


@parametrize_codec_or_dict
def test_dump_untagged_recursive_union_bounds_matches_past_the_depth_limit(codec):
    # Remembered results keep each nested pick of a recursive union from walking every level
    # again before the depth limit ends it.
    node = CountingFanNode.__new__(CountingFanNode)
    node.v, node.reads = 1.5, []
    node.items = [node, node]
    with pytest.raises(RecursionError):
        Serializer(Union[FanNode[int], FanNode[str]], codec=codec, max_recursion_depth=48).dump(node)
    assert len(node.reads) < 40 * 48


@parametrize_codec_or_dict
def test_dump_untagged_recursive_union_matches_a_deep_chain_in_linear_reads(codec):
    # Each member is decided last (`v` after `kids`), so without remembered results every
    # member above would walk the chain again. The top value matches neither member, so this
    # counts one pick.
    reads: list[int] = []
    node = None
    for v in ['x'] * 99 + [1.5]:
        node_ = CountingFanNode.__new__(CountingFanNode)
        node_.v, node_.reads, node_.items = v, reads, [node] if node else []
        node = node_
    with pytest.raises(SchemaValidationError):
        Serializer(Union[FanNode[int], FanNode[str]], codec=codec).dump(node)
    assert len(reads) < 10 * 100


def _fan_chain(values: list[Any]) -> tuple[Any, list[int]]:
    reads: list[int] = []
    node = None
    for v in values:
        node_ = CountingFanNode.__new__(CountingFanNode)
        node_.v, node_.reads, node_.items = v, reads, [node] if node else []
        node = node_
    return node, reads


@parametrize_codec_or_dict
def test_dump_untagged_recursive_union_dumps_a_deep_chain_in_bounded_reads(codec):
    # Each nested union picks over its own subtree, so a chain costs reads quadratic in its length.
    node, reads = _fan_chain(['x'] * 80)
    Serializer(Union[FanNode[int], FanNode[str]], codec=codec).dump(node)
    assert len(reads) < 2 * 80 * 80


class CycleEnd(TypedDict):
    x: int


class CycleNode(TypedDict):
    kids: list['CycleNode']
    alt: Union['CycleNode', CycleEnd, None]


class CycleGood(TypedDict):
    root: CycleNode
    keep: XY


class CycleBad(TypedDict):
    root: CycleEnd
    keep: XA


def _cycle_node(*kids: Any) -> dict[str, Any]:
    return {'kids': list(kids), 'alt': None}


@parametrize_codec_or_dict
def test_dump_untagged_union_does_not_keep_a_result_that_depends_on_an_open_cycle(codec):
    a = _cycle_node()
    b = _cycle_node(a)
    b['x'] = 1
    a['alt'] = b
    value = {'root': {**_cycle_node(a, _cycle_node(b)), 'x': 0}, 'keep': XY(4, 5)}

    def outcome(s: Serializer[Any]) -> Any:
        try:
            return s.dump(value)
        except RecursionError:
            return RecursionError

    alone = outcome(Serializer(CycleGood, codec=codec))
    assert outcome(Serializer(Union[CycleGood, CycleBad], codec=codec)) == alone


@dataclass
class HeadroomBase:
    x: int


@dataclass
class HeadroomTree(HeadroomBase):
    kids: list['HeadroomTree']


def _dump_outcome(s: Serializer[Any], value: Any) -> Any:
    try:
        return s.dump(value)
    except RecursionError:
        return RecursionError


@parametrize_codec_or_dict
def test_dump_untagged_union_reuses_a_match_only_with_enough_depth_left(codec):
    # The leaf matched near the top must not count as a match where it sits too deep: reused
    # there, the last kid would demote the tree to its base instead of raising like a copy does.
    def tree(leaf: Callable[[], HeadroomTree]) -> HeadroomTree:
        bad = HeadroomTree.__new__(HeadroomTree)
        bad.x, bad.kids = 'bad', []
        return HeadroomTree(0, [leaf(), HeadroomTree(2, [HeadroomTree(3, [leaf()])]), bad])

    shared = HeadroomTree(1, [])
    s = Serializer(Union[HeadroomTree, HeadroomBase], codec=codec, max_recursion_depth=10)
    assert _dump_outcome(s, tree(lambda: shared)) is RecursionError
    assert _dump_outcome(s, tree(lambda: HeadroomTree(1, []))) is RecursionError


class SelfEnd(TypedDict):
    x: int


class SelfNode(TypedDict):
    kids: list[Union['SelfNode', SelfEnd]]
    x: int


@parametrize_codec_or_dict
@pytest.mark.parametrize('root', [Union[SelfNode, SelfEnd], SelfNode], ids=['union', 'node'])
def test_dump_untagged_union_of_a_value_that_contains_itself_raises(codec, root):
    # Each pick proves SelfNode by falling back to SelfEnd at the back edge; dumping it anyway
    # would unroll the value into a tree exponential in the depth limit.
    value: dict[str, Any] = {'x': 1}
    value['kids'] = [value, value]
    with pytest.raises(RecursionError):
        Serializer(root, codec=codec, max_recursion_depth=24).dump(value)


class DenseWrap(TypedDict):
    root: SelfNode
    stop: int


class DenseOther(TypedDict):
    root: SelfEnd
    stop: str


def test_dump_untagged_union_of_a_densely_cyclic_value_ends():
    nodes: list[dict[str, Any]] = [{'x': 1} for _ in range(8)]
    for node in nodes:
        node['kids'] = nodes
    s = Serializer(Union[DenseWrap, DenseOther], max_recursion_depth=40)
    with pytest.raises(RecursionError):
        s.dump({'root': nodes[0], 'stop': 's'})


@parametrize_codec_or_dict
def test_dump_untagged_union_of_tuples_counts_tuple_depth_on_every_path(codec):
    s = Serializer(Union[tuple[HeadroomTree], tuple[HeadroomBase]], codec=codec, max_recursion_depth=2)
    with pytest.raises(RecursionError):
        s.dump((HeadroomTree(1, []),))


def _near_limit_value() -> dict[str, Any]:
    return {'payload': {'kind': 'a', 'child': {'kind': 'b', 'child': None}}, 'keep': XY(4, 5)}


@parametrize_codec_or_dict
@pytest.mark.parametrize(
    ('root', 'value', 'depth'),
    [
        (Union[SelfNested, LeafNested], {'kind': 'a', 'child': {'kind': 'b', 'child': None}}, 2),
        (Union[PayloadFirstA, KindB], {'kind': 'b', 'payload': DeepNode(1, DeepNode(2, DeepNode(3, DeepNode(4))))}, 4),
        (Union[KeepsXY, KeepsXA], _near_limit_value(), 3),
        (Union[list[KeepsXY], list[KeepsXA]], [_near_limit_value() for _ in range(40)], 4),
    ],
    ids=['first-member', 'payload-first', 'nested-union', 'many-values'],
)
def test_dump_untagged_union_raises_when_a_member_before_a_match_reaches_the_depth_limit(codec, root, value, depth):
    # As the plain loop: skipping the member would cut the value short at the depth limit.
    with pytest.raises(RecursionError):
        Serializer(root, codec=codec, max_recursion_depth=depth).dump(value)


@parametrize_codec_or_dict
@pytest.mark.parametrize('root', [Union[SelfNode, SelfEnd], SelfNode], ids=['union', 'node'])
def test_dump_untagged_union_of_a_ring_longer_than_the_depth_limit_raises(codec, root):
    # Each node's kids are the next node twice: cut short at the limit, the ring would unroll
    # into a tree exponential in the depth limit.
    nodes: list[dict[str, Any]] = [{'x': i} for i in range(12)]
    for i, node in enumerate(nodes):
        node['kids'] = [nodes[(i + 1) % 12]] * 2
    with pytest.raises(RecursionError):
        Serializer(root, codec=codec, max_recursion_depth=30).dump(nodes[0])


@parametrize_codec_or_dict
@pytest.mark.parametrize('kind', [datetime.date, datetime.time, datetime.datetime, Never])
@pytest.mark.parametrize('depth', [3, 4, 1000])
def test_dump_untagged_union_match_rules_out_a_leaf_dump_rejects_before_a_deep_payload(codec, kind, depth):
    # Leaves the union guard lets through (a str for a date) must not match: the deep payload
    # behind them would make the outer union pick by the depth limit, not by `keep`.
    deep = TypedDict('deep', {'kind': kind, 'data': DeepNode})  # type: ignore[misc]
    shallow = TypedDict('shallow', {'kind': str, 'data': DeepBase})  # type: ignore[misc]
    with_xa = TypedDict('with_xa', {'payload': Union[deep, shallow], 'keep': XA})  # type: ignore[misc,valid-type]
    with_xy = TypedDict('with_xy', {'payload': shallow, 'keep': XY})  # type: ignore[misc,valid-type]
    value = {'payload': {'kind': 's', 'data': DeepNode(1, DeepNode(2))}, 'keep': XY(4, 5)}
    s = Serializer(Union[with_xa, with_xy], codec=codec, max_recursion_depth=depth)
    assert as_python(codec, s.dump(value))['keep'] == {'x': 4, 'y': 5}
