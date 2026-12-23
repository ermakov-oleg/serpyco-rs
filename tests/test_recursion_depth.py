"""Recursion-depth guard converts cycles and excessive nesting into a
`RecursionError` instead of overflowing the Rust thread stack.

Tests pin an explicit low ``max_recursion_depth`` so they exercise the guard
without depending on the platform's actual stack size, or a small stack to exercise
the check of the stack itself.
"""

import platform
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Annotated, Any, Optional

import pytest

from serpyco_rs import JSON, MSGPACK, SchemaValidationError, Serializer
from serpyco_rs.metadata import deserialize_with


@dataclass
class Node:
    label: str
    next: Optional['Node'] = None


def test_dump_self_cycle_raises_recursion_error():
    s = Serializer(Node, max_recursion_depth=100)
    a = Node('a')
    a.next = a
    with pytest.raises(RecursionError):
        s.dump(a)


def test_dump_two_node_cycle_raises_recursion_error():
    s = Serializer(Node, max_recursion_depth=100)
    a = Node('a')
    b = Node('b')
    a.next = b
    b.next = a
    with pytest.raises(RecursionError):
        s.dump(a)


def test_dump_deep_chain_raises_recursion_error():
    root = Node('0')
    cur = root
    for i in range(1, 500):
        cur.next = Node(str(i))
        cur = cur.next

    s = Serializer(Node, max_recursion_depth=100)
    with pytest.raises(RecursionError):
        s.dump(root)


def test_load_deep_chain_raises_recursion_error():
    raw: Optional[dict] = None
    for i in range(500 - 1, -1, -1):
        raw = {'label': str(i), 'next': raw}

    s = Serializer(Node, max_recursion_depth=100)
    with pytest.raises(RecursionError):
        s.load(raw)


@pytest.mark.parametrize('codec', [None, JSON, MSGPACK])
def test_nested_tuples_count_as_depth(codec):
    t, value = int, 1
    for _ in range(20):
        t, value = tuple[t], (value,)
    raw = Serializer(t, codec=codec).dump(value)

    s = Serializer(t, codec=codec, max_recursion_depth=10)
    with pytest.raises(RecursionError):
        s.dump(value)
    with pytest.raises(RecursionError):
        s.load(raw)


def test_shallow_nesting_still_works():
    root = Node('0')
    cur = root
    for i in range(1, 100):
        cur.next = Node(str(i))
        cur = cur.next

    s = Serializer(Node)
    out = s.dump(root)
    depth = 0
    c = out
    while isinstance(c.get('next'), dict):
        depth += 1
        c = c['next']
    assert depth == 99


def test_custom_max_recursion_depth_can_be_raised():
    root = Node('0')
    cur = root
    for i in range(1, 300):
        cur.next = Node(str(i))
        cur = cur.next

    s = Serializer(Node, max_recursion_depth=2000)
    out = s.dump(root)
    depth = 0
    c = out
    while isinstance(c.get('next'), dict):
        depth += 1
        c = c['next']
    assert depth == 299


def _endless_input(codec):
    if codec is JSON:
        return b'{"label": "a", "next": ' * 100_000
    if codec is MSGPACK:
        return b'\x82\xa5label\xa1a\xa4next' * 100_000
    raw = {'label': 'a'}
    raw['next'] = raw
    return raw


@pytest.fixture
def small_stack_thread():
    if sys.platform == 'linux' and platform.libc_ver()[0] != 'glibc':
        pytest.skip('the stack size is unknown on musl, only max_recursion_depth guards there')
    previous = threading.stack_size(512 * 1024)
    try:
        with ThreadPoolExecutor(1) as pool:
            yield lambda func, *args: pool.submit(func, *args).result()
    finally:
        threading.stack_size(previous)


@pytest.mark.parametrize('method', ['load', 'dump'])
@pytest.mark.parametrize('codec', [None, JSON, MSGPACK], ids=str)
def test_small_thread_stack(small_stack_thread, codec, method):
    # The stack ends long before `max_recursion_depth`: checking the depth alone would crash the process.
    s = Serializer(Node, codec=codec, max_recursion_depth=1_000_000)
    cycle = Node('a')
    cycle.next = cycle
    value = cycle if method == 'dump' else _endless_input(codec)

    with pytest.raises(RecursionError, match='stack'):
        small_stack_thread(getattr(s, method), value)
    cycle.next = None


def _load_bad_label_at_every_depth():
    # Rendering the nested label for the error text recurses too, on what the depth check left.
    s = Serializer(Node, codec=MSGPACK, max_recursion_depth=1_000_000)
    depth = 0
    while True:
        with pytest.raises(SchemaValidationError):
            s.load(b'\x82\xa5label\xa1a\xa4next' * depth + b'\x81\xa5label' + b'\x91' * 80 + b'\x01')
        depth += 1


def test_small_thread_stack_error_rendering(small_stack_thread):
    with pytest.raises(RecursionError, match='stack'):
        small_stack_thread(_load_bad_label_at_every_depth)


def _hook(_):
    with pytest.raises(RecursionError, match='stack'):
        _load_bad_label_at_every_depth()


@dataclass
class Outer:
    next: Optional['Outer'] = None
    hook: Annotated[Any, deserialize_with(_hook)] = None


def test_small_thread_stack_nested_serializer(small_stack_thread):
    # A serializer called back from Python starts on the little stack the outer one has left.
    s = Serializer(Outer, max_recursion_depth=1_000_000)

    def load_at_every_depth():
        raw = {'hook': 1}
        while True:
            s.load(raw)
            raw = {'next': raw}

    with pytest.raises(RecursionError, match='stack'):
        small_stack_thread(load_at_every_depth)
