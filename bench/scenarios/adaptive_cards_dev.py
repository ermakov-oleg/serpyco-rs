"""Microsoft Adaptive Cards samples held out from training, same models (microsoft/AdaptiveCards, MIT)."""

from ._adaptive_cards_models import AdaptiveCard
from ._data import read_jsonl


ROOT = AdaptiveCard
SERIALIZER_KWARGS = {'camelcase_fields': True, 'omit_none': True}
KIND = 'dev'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/adaptive_cards_dev.jsonl.gz')
