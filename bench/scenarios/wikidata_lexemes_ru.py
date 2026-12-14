"""Russian Wikidata lexemes (Special:EntityData, CC0): nouns, verbs and adjectives with forms and senses."""

from ._data import read_jsonl
from ._wikidata_lexeme_models import LexemesResponse


ROOT = LexemesResponse
SERIALIZER_KWARGS: dict = {}
KIND = 'final'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/wikidata_lexemes_ru.jsonl.gz')
