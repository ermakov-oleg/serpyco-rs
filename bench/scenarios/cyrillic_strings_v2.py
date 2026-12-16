"""Russian titles and abstracts as bare JSON string arrays, second held-out set (OpenAlex API, CC0)."""

from ._data import read_jsonl


ROOT = list[str]
SERIALIZER_KWARGS: dict = {}
KIND = 'final'
GROUP = 'strings'
OPS = ('json_load', 'msgpack_load')


def payloads() -> list[bytes]:
    return read_jsonl('holdout/cyrillic_strings_v2.jsonl.gz')
