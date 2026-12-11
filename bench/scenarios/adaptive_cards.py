"""Microsoft Adaptive Cards v1.5 samples: server-driven UI, recursive element tree tagged by `type` (MIT)."""

from ._adaptive_cards_models import AdaptiveCard
from ._data import read_jsonl


ROOT = AdaptiveCard
SERIALIZER_KWARGS = {'camelcase_fields': True, 'omit_none': True}
KIND = 'train'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('adaptive_cards.jsonl.gz')
