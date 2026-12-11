"""Synthetic real-estate search responses with Cyrillic text, open enums and optional fields.

Generated at call time from `random.Random(313)` and `data/listing_words.jsonl.gz`, a written-for-this-repository
Russian vocabulary. Each line of that file is `{"category": ..., "items": [...]}`; the `fragments` category holds
a name -> string object (prefixes, the area unit, the agency name template), the others are lists.
6 documents of 30 offers each; documents 1 and 4 (0-based) have their keys shuffled (recursively).
"""

import json
import random
from typing import Any

from ._data import read_jsonl
from ._listing_models import SearchResponse, open_enum_resolver


ROOT = SearchResponse
SERIALIZER_KWARGS: dict = {
    'camelcase_fields': True,
    'omit_none': True,
    'force_default_for_optional': True,
    'naive_datetime_to_utc': True,
    'custom_type_resolver': open_enum_resolver,
}
KIND = 'train'
GROUP = 'flat'

SEED = 313
DOCS = 6
SHUFFLED_DOCS = (1, 4)
OFFERS_PER_DOC = 30
UNKNOWN_ENUM_SHARE = 0.05

ENUM_VALUES = {
    'deal_type': (['sale', 'rent', 'daily_rent'], ['barter', 'auction']),
    'property_type': (['flat', 'room', 'house', 'land', 'commercial', 'garage'], ['coworking', 'parking_lot']),
    'status': (['active', 'draft', 'archived', 'moderation'], ['paused', 'sold_out']),
    'renovation': (['none', 'cosmetic', 'euro', 'designer'], ['shell', 'turnkey']),
}
# Always aware: naive_datetime_to_utc only affects dump, so naive input would not round-trip in check.py.
TIME_ZONES = ('+03:00', '+00:00', '+05:00')


def _vocabulary() -> dict[str, Any]:
    vocab = {}
    for line in read_jsonl('listing_words.jsonl.gz'):
        doc = json.loads(line)
        vocab[doc['category']] = doc['items']
    return vocab


def _enum(rng: random.Random, field: str) -> str:
    known, unknown = ENUM_VALUES[field]
    return rng.choice(unknown if rng.random() < UNKNOWN_ENUM_SHARE else known)


def _description(rng: random.Random, vocab: dict[str, Any]) -> str:
    target = rng.randint(300, 1500)
    sentences: list[str] = []
    length = 0
    while length < target:
        sentence = rng.choice(vocab['sentences'])
        sentences.append(sentence)
        length += len(sentence) + 1
    return ' '.join(sentences)


def _timestamp(rng: random.Random) -> str:
    day = f'2024-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}'
    stamp = f'{day}T{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}'
    return stamp + rng.choice(TIME_ZONES)


def _person(rng: random.Random, vocab: dict[str, Any]) -> str:
    female = rng.random() < 0.5
    first = rng.choice(vocab['first_names_f' if female else 'first_names_m'])
    last = rng.choice(vocab['last_names'])
    return f'{first} {last}{vocab["fragments"]["female_suffix"] if female else ""}'


def _phone(rng: random.Random) -> str:
    return f'+7 (9{rng.randint(10, 99)}) {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}'


def _agent(rng: random.Random, vocab: dict[str, Any]) -> dict[str, Any]:
    agent: dict[str, Any] = {
        'name': _person(rng, vocab),
        'phone': _phone(rng),
        'kind': rng.choice(['owner', 'agent', 'developer']),
    }
    if rng.random() < 0.7:
        agent['agency'] = vocab['fragments']['agency_template'].format(rng.choice(vocab['agency_words']))
    if rng.random() < 0.5:
        agent['rating'] = round(rng.uniform(3, 5), 1)
    return agent


def _price(rng: random.Random, area: float) -> dict[str, Any]:
    amount = rng.randint(30, 400) * 50_000
    price: dict[str, Any] = {'amount': amount, 'currency': rng.choice(['RUB', 'RUB', 'USD'])}
    if rng.random() < 0.7:
        price['per_sqm'] = int(amount / area)
    if rng.random() < 0.4:
        price['mortgage_possible'] = rng.random() < 0.5
    return price


def _offer(rng: random.Random, vocab: dict[str, Any], offer_id: int) -> dict[str, Any]:
    frag = vocab['fragments']
    pick = rng.choice
    chance = rng.random
    area = round(rng.uniform(18, 180), 1)
    rooms = rng.randint(1, 5)
    floors_total = rng.randint(2, 25)
    floor = rng.randint(1, floors_total)
    street, house = pick(vocab['streets']), rng.randint(1, 120)
    city, district = pick(vocab['cities']), pick(vocab['districts'])
    contact = _person(rng, vocab)
    title = f'{pick(vocab["title_adjectives"])} {pick(vocab["property_nouns"])}, {area} {frag["area_unit"]}, {street}'
    id_hex = f'{rng.getrandbits(128):032x}'
    uuid = f'{id_hex[:8]}-{id_hex[8:12]}-4{id_hex[13:16]}-a{id_hex[17:20]}-{id_hex[20:]}'
    slug = f'offer-{offer_id}-{rng.randint(1000, 9999)}'
    photos = []
    for n in range(rng.randint(2, 8)):
        photo: dict[str, Any] = {
            'url': f'https://img.example.test/{offer_id}/{n}.jpg',
            'width': rng.choice([800, 1024, 1280]),
            'height': rng.choice([600, 768, 960]),
            'is_main': n == 0,
        }
        if chance() < 0.3:
            photo['caption'] = pick(vocab['layout_comments'])
        photos.append(photo)
    building: dict[str, Any] = {'floors': floors_total, 'has_elevator': floors_total > 5 and chance() < 0.9}
    for key, value in (
        ('material', pick(vocab['building_materials'])),
        ('entrances', rng.randint(1, 8)),
        ('year', rng.randint(1950, 2024)),
    ):
        if chance() < 0.6:
            building[key] = value
    geo: dict[str, Any] = {'lat': round(rng.uniform(54, 60), 6), 'lon': round(rng.uniform(30, 60), 6)}
    if chance() < 0.5:
        geo['district_id'] = rng.randint(1, 500)

    offer: dict[str, Any] = {
        'id': offer_id,
        'uuid': uuid,
        'external_id': f'ext-{rng.randint(10**7, 10**8)}',
        'slug': slug,
        'title': title,
        'description': _description(rng, vocab),
        **{field: _enum(rng, field) for field in ENUM_VALUES},
        'rooms': rooms,
        'floor': floor,
        'floors_total': floors_total,
        'total_area': area,
        'living_area': round(area * rng.uniform(0.5, 0.8), 1),
        'price': _price(rng, area),
        'geo': geo,
        'building': building,
        'agent': _agent(rng, vocab),
        'photos': photos,
        'tags': rng.sample(vocab['amenities'], rng.randint(0, 4)),
        'created_at': _timestamp(rng),
        'updated_at': _timestamp(rng),
        'url': f'https://listings.example.test/offer/{slug}',
        'city': city,
        'district': f'{district} {frag["district_suffix"]}',
        'street': f'{frag["street_prefix"]} {street}',
        'house': f'{frag["house_prefix"]} {house}',
        'address': f'{frag["city_prefix"]} {city}, {frag["street_prefix"]} {street}, {frag["house_prefix"]} {house}',
        'contact_name': contact,
        'contact_phone': _phone(rng),
        'is_new_building': chance() < 0.3,
        'has_balcony': chance() < 0.6,
        'is_verified': chance() < 0.7,
        'views_count': rng.randint(0, 5000),
        'favorites_count': rng.randint(0, 300),
        'photos_count': len(photos),
    }
    optional: dict[str, Any] = {
        'published_at': _timestamp(rng),
        'available_from': f'2025-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}',
        'deposit': f'{rng.randint(1, 20) * 5000}.00',
        'amenities': rng.sample(vocab['amenities'], rng.randint(1, 8)),
        'documents': [f'doc-{rng.randint(100, 999)}.pdf' for _ in range(rng.randint(1, 3))],
        'old_price': _price(rng, area),
        'owner': _agent(rng, vocab),
        'year_built': rng.randint(1950, 2024),
        'ceiling_height_cm': rng.choice([250, 270, 300, 320]),
        'version': rng.randint(1, 30),
        'is_apartments': chance() < 0.1,
        'is_exclusive': chance() < 0.2,
        'is_pet_friendly': chance() < 0.5,
        'layout_comment': pick(vocab['layout_comments']),
        'building_name': f'{frag["complex_prefix"]} {pick(vocab["agency_words"])}',
        'flat_number': str(rng.randint(1, 400)),
        'subway_note': pick(vocab['sentences']),
        'video_url': f'https://video.example.test/{offer_id}',
        'virtual_tour_url': f'https://tour.example.test/{offer_id}',
        'parking_info': pick(vocab['parking_info']),
        'heating_type': pick(vocab['heating_types']),
        'window_view': pick(vocab['window_views']),
        'balcony_type': pick(vocab['balcony_types']),
    }
    presence = rng.uniform(0.3, 0.8)
    offer.update({key: value for key, value in optional.items() if chance() < presence})
    return offer


def _shuffled(rng: random.Random, value: Any) -> Any:
    if isinstance(value, dict):
        keys = list(value)
        rng.shuffle(keys)
        return {k: _shuffled(rng, value[k]) for k in keys}
    if isinstance(value, list):
        return [_shuffled(rng, v) for v in value]
    return value


def payloads() -> list[bytes]:
    rng = random.Random(SEED)
    vocab = _vocabulary()
    docs = []
    offer_id = 100_000
    for index in range(DOCS):
        offers = []
        for _ in range(OFFERS_PER_DOC):
            offer_id += rng.randint(1, 50)
            offers.append(_offer(rng, vocab, offer_id))
        doc: dict[str, Any] = {
            'offers': offers,
            'total_count': rng.randint(OFFERS_PER_DOC, 20_000),
            'page': index + 1,
            'page_size': OFFERS_PER_DOC,
            'has_next': True,
            'took_ms': rng.randint(5, 400),
        }
        doc = _camel(doc)
        if index in SHUFFLED_DOCS:
            doc = _shuffled(rng, doc)
        docs.append(json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode())
    return docs


def _camel(value: Any) -> Any:
    if isinstance(value, dict):
        return {_to_camel(k): _camel(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_camel(v) for v in value]
    return value


def _to_camel(name: str) -> str:
    head, *tail = name.split('_')
    return head + ''.join(part.capitalize() for part in tail)
