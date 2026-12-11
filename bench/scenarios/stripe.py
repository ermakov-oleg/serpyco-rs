"""Stripe API objects: list envelopes and single objects tagged by `object` (stripe/openapi fixtures, MIT)."""

from typing import Annotated

from serpyco_rs.metadata import Discriminator

from ._data import read_jsonl
from ._stripe_models import (
    BalanceTransaction,
    Charge,
    Customer,
    ListObject,
    PaymentIntent,
    PaymentMethod,
    Price,
    Product,
)


StripeObject = Annotated[
    Customer | Charge | PaymentIntent | Product | Price | BalanceTransaction | PaymentMethod,
    Discriminator('object'),
]

ROOT = Annotated[
    ListObject[StripeObject] | Customer | Charge | PaymentIntent | Product | Price | BalanceTransaction | PaymentMethod,
    Discriminator('object'),
]
SERIALIZER_KWARGS: dict = {}
KIND = 'train'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('stripe.jsonl.gz')
