"""Stripe Connect/billing objects of other types than the training set, same shared sub-models (stripe/openapi, MIT)."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, Literal

from serpyco_rs.metadata import Discriminator

from ._data import read_jsonl
from ._stripe_models import (
    Address,
    BalanceTransaction,
    Charge,
    ListObject,
    PaymentIntent,
)


class AccountType(Enum):
    CUSTOM = 'custom'
    EXPRESS = 'express'
    NONE = 'none'
    STANDARD = 'standard'


class BusinessType(Enum):
    COMPANY = 'company'
    GOVERNMENT_ENTITY = 'government_entity'
    INDIVIDUAL = 'individual'
    NON_PROFIT = 'non_profit'


class DisabledReason(Enum):
    ACTION_REQUIRED_REQUESTED_CAPABILITIES = 'action_required.requested_capabilities'
    LISTED = 'listed'
    OTHER = 'other'
    PLATFORM_PAUSED = 'platform_paused'
    REJECTED_FRAUD = 'rejected.fraud'
    REJECTED_INCOMPLETE_VERIFICATION = 'rejected.incomplete_verification'
    REJECTED_LISTED = 'rejected.listed'
    REJECTED_OTHER = 'rejected.other'
    REJECTED_PLATFORM_FRAUD = 'rejected.platform_fraud'
    REJECTED_PLATFORM_OTHER = 'rejected.platform_other'
    REJECTED_PLATFORM_TERMS_OF_SERVICE = 'rejected.platform_terms_of_service'
    REJECTED_TERMS_OF_SERVICE = 'rejected.terms_of_service'
    REQUIREMENTS_PAST_DUE = 'requirements.past_due'
    REQUIREMENTS_PENDING_VERIFICATION = 'requirements.pending_verification'
    UNDER_REVIEW = 'under_review'


class PayoutInterval(Enum):
    DAILY = 'daily'
    MANUAL = 'manual'
    MONTHLY = 'monthly'
    WEEKLY = 'weekly'


class HolderType(Enum):
    COMPANY = 'company'
    INDIVIDUAL = 'individual'


class BankAccountStatus(Enum):
    ERRORED = 'errored'
    NEW = 'new'
    VALIDATED = 'validated'
    VERIFICATION_FAILED = 'verification_failed'
    VERIFIED = 'verified'


class CouponDuration(Enum):
    FOREVER = 'forever'
    ONCE = 'once'
    REPEATING = 'repeating'


class VerificationStatus(Enum):
    PENDING = 'pending'
    UNVERIFIED = 'unverified'
    VERIFIED = 'verified'


@dataclass(kw_only=True)
class AnnualRevenue:
    amount: int | None = None
    currency: str | None = None
    fiscal_year_end: str | None = None


@dataclass(kw_only=True)
class BusinessProfile:
    annual_revenue: AnnualRevenue | None = None
    estimated_worker_count: int | None = None
    mcc: str | None = None
    name: str | None = None
    product_description: str | None = None
    support_address: Address | None = None
    support_email: str | None = None
    support_phone: str | None = None
    support_url: str | None = None
    url: str | None = None


@dataclass(kw_only=True)
class RequirementsError:
    code: str
    reason: str
    requirement: str


@dataclass(kw_only=True)
class Requirements:
    alternatives: list[dict[str, list[str]]] = field(default_factory=list)
    currently_due: list[str] = field(default_factory=list)
    errors: list[RequirementsError] = field(default_factory=list)
    eventually_due: list[str] = field(default_factory=list)
    past_due: list[str] = field(default_factory=list)
    pending_verification: list[str] = field(default_factory=list)
    current_deadline: int | None = None
    disabled_reason: DisabledReason | None = None


@dataclass(kw_only=True)
class TosAcceptance:
    date: int | None = None
    ip: str | None = None
    user_agent: str | None = None


@dataclass(kw_only=True)
class Branding:
    icon: str | None = None
    logo: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None


@dataclass(kw_only=True)
class DeclineOn:
    avs_failure: bool
    cvc_failure: bool


@dataclass(kw_only=True)
class CardPaymentsSettings:
    decline_on: DeclineOn | None = None
    statement_descriptor_prefix: str | None = None


@dataclass(kw_only=True)
class PayoutSchedule:
    delay_days: int
    interval: PayoutInterval
    monthly_anchor: int | None = None
    weekly_anchor: str | None = None


@dataclass(kw_only=True)
class PayoutSettings:
    debit_negative_balances: bool
    schedule: PayoutSchedule
    statement_descriptor: str | None = None


@dataclass(kw_only=True)
class DashboardSettings:
    display_name: str | None = None
    timezone: str | None = None


@dataclass(kw_only=True)
class AccountSettings:
    branding: Branding | None = None
    card_payments: CardPaymentsSettings | None = None
    dashboard: DashboardSettings | None = None
    payouts: PayoutSettings | None = None


@dataclass(kw_only=True)
class Controller:
    type: str
    is_controller: bool | None = None


@dataclass(kw_only=True)
class BankAccount:
    id: str
    object: Literal['bank_account']
    country: str
    currency: str
    last4: str
    status: BankAccountStatus
    account_holder_name: str | None = None
    account_holder_type: HolderType | None = None
    account_type: str | None = None
    bank_name: str | None = None
    customer: str | None = None
    fingerprint: str | None = None
    metadata: dict[str, str] | None = None
    routing_number: str | None = None


@dataclass(kw_only=True)
class Account:
    id: str
    object: Literal['account']
    country: str
    created: int
    charges_enabled: bool
    details_submitted: bool
    payouts_enabled: bool
    metadata: dict[str, str]
    type: AccountType
    business_profile: BusinessProfile | None = None
    business_type: BusinessType | None = None
    capabilities: dict[str, str] | None = None
    controller: Controller | None = None
    default_currency: str | None = None
    email: str | None = None
    external_accounts: ListObject[BankAccount] | None = None
    future_requirements: Requirements | None = None
    requirements: Requirements | None = None
    settings: AccountSettings | None = None
    tos_acceptance: TosAcceptance | None = None


@dataclass(kw_only=True)
class DateOfBirth:
    day: int | None = None
    month: int | None = None
    year: int | None = None


@dataclass(kw_only=True)
class Relationship:
    director: bool | None = None
    executive: bool | None = None
    legal_guardian: bool | None = None
    owner: bool | None = None
    representative: bool | None = None
    percent_ownership: float | None = None
    title: str | None = None


@dataclass(kw_only=True)
class VerificationDocument:
    back: str | None = None
    front: str | None = None
    details: str | None = None
    details_code: str | None = None


@dataclass(kw_only=True)
class PersonVerification:
    status: VerificationStatus
    additional_document: VerificationDocument | None = None
    document: VerificationDocument | None = None
    details: str | None = None
    details_code: str | None = None


@dataclass(kw_only=True)
class Person:
    id: str
    object: Literal['person']
    account: str
    created: int
    metadata: dict[str, str]
    additional_tos_acceptances: dict[str, TosAcceptance] | None = None
    dob: DateOfBirth | None = None
    first_name: str | None = None
    last_name: str | None = None
    future_requirements: Requirements | None = None
    requirements: Requirements | None = None
    id_number_provided: bool | None = None
    ssn_last_4_provided: bool | None = None
    relationship: Relationship | None = None
    verification: PersonVerification | None = None


@dataclass(kw_only=True)
class Coupon:
    id: str
    object: Literal['coupon']
    created: int
    duration: CouponDuration
    livemode: bool
    metadata: dict[str, str]
    times_redeemed: int
    amount_off: int | None = None
    currency: str | None = None
    duration_in_months: int | None = None
    max_redemptions: int | None = None
    name: str | None = None
    percent_off: float | None = None
    redeem_by: int | None = None
    valid: bool | None = None


@dataclass(kw_only=True)
class RefundDestinationCard:
    type: str


@dataclass(kw_only=True)
class RefundDestinationDetails:
    type: str
    card: RefundDestinationCard | None = None


@dataclass(kw_only=True)
class Refund:
    id: str
    object: Literal['refund']
    amount: int
    created: int
    currency: str
    balance_transaction: BalanceTransaction | str | None = None
    charge: Charge | str | None = None
    destination_details: RefundDestinationDetails | None = None
    metadata: dict[str, str] | None = None
    payment_intent: PaymentIntent | str | None = None
    reason: str | None = None
    receipt_number: str | None = None
    status: str | None = None


DevObject = Annotated[Account | BankAccount | Person | Coupon | Refund, Discriminator('object')]

ROOT = Annotated[
    ListObject[DevObject] | Account | BankAccount | Person | Coupon | Refund,
    Discriminator('object'),
]
SERIALIZER_KWARGS: dict = {}
KIND = 'dev'
GROUP = 'tagged'


def payloads() -> list[bytes]:
    return read_jsonl('holdout/stripe_dev.jsonl.gz')
