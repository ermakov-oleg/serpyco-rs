"""A list resized while it is being dumped or loaded: an error or a consistent result, never a read past its end (#345)."""

import threading
from collections.abc import Sequence
from typing import Annotated, Any, Optional

import pytest
from serpyco_rs import Codec, Serializer
from serpyco_rs.metadata import CustomEncoder

from tests._codecs import load_any, parametrize_codec, parametrize_codec_or_dict


def make(t: Any, codec: Optional[Codec]) -> Serializer[Any]:
    return Serializer(t) if codec is None else Serializer(t, codec=codec)


def clearing(items: list[int]) -> CustomEncoder[int, int]:
    def callback(value: int) -> int:
        items.clear()
        return value

    return CustomEncoder(serialize=callback, deserialize=callback)


@parametrize_codec_or_dict
@pytest.mark.parametrize('container', [list, Sequence, 'var_tuple'])
def test_dump_of_list_shrunk_by_item_callback(codec, container):
    items = [1, 2, 3, 4]
    item = Annotated[int, clearing(items)]
    t = tuple[item, ...] if container == 'var_tuple' else container[item]  # type: ignore[index]
    serializer = make(t, codec)
    with pytest.raises(RuntimeError, match='list changed size'):
        serializer.dump(items)


def test_dict_load_of_list_shrunk_by_item_callback():
    items = [1, 2, 3, 4]
    with pytest.raises(RuntimeError, match='list changed size'):
        Serializer(list[Annotated[int, clearing(items)]]).load(items)


class ClearingKey:
    def __init__(self, items: list[Any]) -> None:
        self.items = items

    def __str__(self) -> str:
        self.items.clear()
        return 'k'


@parametrize_codec
def test_any_dump_of_list_shrunk_by_key_str(codec):
    items: list[Any] = []
    items.extend([{ClearingKey(items): 1}, 2, 3])
    with pytest.raises(RuntimeError, match='list changed size'):
        Serializer(Any, codec=codec).dump(items)


@parametrize_codec_or_dict
def test_dump_of_list_grown_by_item_callback_stays_consistent(codec):
    items = [1, 2, 3]

    def growing(value: int) -> int:
        items.append(value)
        return value

    serializer = make(list[Annotated[int, CustomEncoder(serialize=growing)]], codec)
    dumped = serializer.dump(items)
    # Items past the size seen up front are left out; a sized header still matches its items.
    assert (dumped if codec is None else load_any(codec, dumped)) == [1, 2, 3]


@parametrize_codec_or_dict
@pytest.mark.parametrize('t', [list[int], Any])
def test_dump_while_another_thread_resizes_the_list(codec, t):
    # Exercises real races on free-threaded builds; with the GIL a dump sees a stable list.
    if codec is None and t is Any:
        pytest.skip('dict-path dump of Any returns the live list itself')
    serializer = make(t, codec)
    items = list(range(64))
    stop = threading.Event()

    def resize() -> None:
        while not stop.is_set():
            items.clear()
            items.extend(range(64))

    thread = threading.Thread(target=resize)
    thread.start()
    try:
        for _ in range(2000):
            try:
                dumped = serializer.dump(items)
            except RuntimeError as e:
                assert 'list changed size' in str(e)
                continue
            result = dumped if codec is None else load_any(codec, dumped)
            assert result == list(range(len(result)))
    finally:
        stop.set()
        thread.join()
