"""Stripe API object models shared by the training and dev Stripe scenarios (stripe/openapi, MIT).

Modeled from spec3.json, limited to the fields the vendored fixtures carry. Expandable fields are
`Expanded | str` with the dataclass arm first (serpyco-rs #321). No `from __future__ import annotations`:
serpyco-rs reads discriminator Literals from the raw `Field.type`.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Generic, Literal, TypeVar


T = TypeVar('T')


class TaxExempt(Enum):
    EXEMPT = 'exempt'
    NONE = 'none'
    REVERSE = 'reverse'


class ChargeStatus(Enum):
    FAILED = 'failed'
    PENDING = 'pending'
    SUCCEEDED = 'succeeded'


class PaymentIntentStatus(Enum):
    CANCELED = 'canceled'
    PROCESSING = 'processing'
    REQUIRES_ACTION = 'requires_action'
    REQUIRES_CAPTURE = 'requires_capture'
    REQUIRES_CONFIRMATION = 'requires_confirmation'
    REQUIRES_PAYMENT_METHOD = 'requires_payment_method'
    SUCCEEDED = 'succeeded'


class CaptureMethod(Enum):
    AUTOMATIC = 'automatic'
    AUTOMATIC_ASYNC = 'automatic_async'
    MANUAL = 'manual'


class ConfirmationMethod(Enum):
    AUTOMATIC = 'automatic'
    MANUAL = 'manual'


class PaymentIntentCancellationReason(Enum):
    ABANDONED = 'abandoned'
    AUTOMATIC = 'automatic'
    DUPLICATE = 'duplicate'
    EXPIRED = 'expired'
    FAILED_INVOICE = 'failed_invoice'
    FRAUDULENT = 'fraudulent'
    REQUESTED_BY_CUSTOMER = 'requested_by_customer'
    VOID_INVOICE = 'void_invoice'


class SetupFutureUsage(Enum):
    OFF_SESSION = 'off_session'
    ON_SESSION = 'on_session'


class BillingScheme(Enum):
    PER_UNIT = 'per_unit'
    TIERED = 'tiered'


class PriceType(Enum):
    ONE_TIME = 'one_time'
    RECURRING = 'recurring'


class TaxBehavior(Enum):
    EXCLUSIVE = 'exclusive'
    INCLUSIVE = 'inclusive'
    UNSPECIFIED = 'unspecified'


class TiersMode(Enum):
    GRADUATED = 'graduated'
    VOLUME = 'volume'


class Interval(Enum):
    DAY = 'day'
    MONTH = 'month'
    WEEK = 'week'
    YEAR = 'year'


class UsageType(Enum):
    LICENSED = 'licensed'
    METERED = 'metered'


class Rounding(Enum):
    DOWN = 'down'
    UP = 'up'


class ApiErrorType(Enum):
    API_ERROR = 'api_error'
    CARD_ERROR = 'card_error'
    IDEMPOTENCY_ERROR = 'idempotency_error'
    INVALID_REQUEST_ERROR = 'invalid_request_error'


class BalanceTransactionType(Enum):
    ADJUSTMENT = 'adjustment'
    ADVANCE = 'advance'
    ADVANCE_FUNDING = 'advance_funding'
    ANTICIPATION_REPAYMENT = 'anticipation_repayment'
    APPLICATION_FEE = 'application_fee'
    APPLICATION_FEE_REFUND = 'application_fee_refund'
    CHARGE = 'charge'
    CLIMATE_ORDER_PURCHASE = 'climate_order_purchase'
    CLIMATE_ORDER_REFUND = 'climate_order_refund'
    CONNECT_COLLECTION_TRANSFER = 'connect_collection_transfer'
    CONTRIBUTION = 'contribution'
    FEE_CREDIT_FUNDING = 'fee_credit_funding'
    INBOUND_TRANSFER = 'inbound_transfer'
    INBOUND_TRANSFER_REVERSAL = 'inbound_transfer_reversal'
    ISSUING_AUTHORIZATION_HOLD = 'issuing_authorization_hold'
    ISSUING_AUTHORIZATION_RELEASE = 'issuing_authorization_release'
    ISSUING_DISPUTE = 'issuing_dispute'
    ISSUING_DISPUTE_PROVISIONAL_CREDIT = 'issuing_dispute_provisional_credit'
    ISSUING_DISPUTE_PROVISIONAL_CREDIT_REVERSAL = 'issuing_dispute_provisional_credit_reversal'
    ISSUING_TRANSACTION = 'issuing_transaction'
    OBLIGATION_OUTBOUND = 'obligation_outbound'
    OBLIGATION_REVERSAL_INBOUND = 'obligation_reversal_inbound'
    PAYMENT = 'payment'
    PAYMENT_FAILURE_REFUND = 'payment_failure_refund'
    PAYMENT_NETWORK_RESERVE_HOLD = 'payment_network_reserve_hold'
    PAYMENT_NETWORK_RESERVE_RELEASE = 'payment_network_reserve_release'
    PAYMENT_REFUND = 'payment_refund'
    PAYMENT_REVERSAL = 'payment_reversal'
    PAYMENT_UNRECONCILED = 'payment_unreconciled'
    PAYOUT = 'payout'
    PAYOUT_CANCEL = 'payout_cancel'
    PAYOUT_FAILURE = 'payout_failure'
    PAYOUT_MINIMUM_BALANCE_HOLD = 'payout_minimum_balance_hold'
    PAYOUT_MINIMUM_BALANCE_RELEASE = 'payout_minimum_balance_release'
    REFUND = 'refund'
    REFUND_FAILURE = 'refund_failure'
    RESERVE_HOLD = 'reserve_hold'
    RESERVE_RELEASE = 'reserve_release'
    RESERVE_TRANSACTION = 'reserve_transaction'
    RESERVED_FUNDS = 'reserved_funds'
    STRIPE_BALANCE_PAYMENT_DEBIT = 'stripe_balance_payment_debit'
    STRIPE_BALANCE_PAYMENT_DEBIT_REVERSAL = 'stripe_balance_payment_debit_reversal'
    STRIPE_FEE = 'stripe_fee'
    STRIPE_FX_FEE = 'stripe_fx_fee'
    TAX_FEE = 'tax_fee'
    TAX_FUND = 'tax_fund'
    TOPUP = 'topup'
    TOPUP_REVERSAL = 'topup_reversal'
    TRANSFER = 'transfer'
    TRANSFER_CANCEL = 'transfer_cancel'
    TRANSFER_FAILURE = 'transfer_failure'
    TRANSFER_REFUND = 'transfer_refund'


class BalanceType(Enum):
    ISSUING = 'issuing'
    PAYMENTS = 'payments'
    REFUND_AND_DISPUTE_PREFUNDING = 'refund_and_dispute_prefunding'
    RISK_RESERVED = 'risk_reserved'


class AllowRedisplay(Enum):
    ALWAYS = 'always'
    LIMITED = 'limited'
    UNSPECIFIED = 'unspecified'


class PaymentMethodType(Enum):
    ACSS_DEBIT = 'acss_debit'
    AFFIRM = 'affirm'
    AFTERPAY_CLEARPAY = 'afterpay_clearpay'
    ALIPAY = 'alipay'
    ALMA = 'alma'
    AMAZON_PAY = 'amazon_pay'
    AU_BECS_DEBIT = 'au_becs_debit'
    BACS_DEBIT = 'bacs_debit'
    BANCONTACT = 'bancontact'
    BILLIE = 'billie'
    BIZUM = 'bizum'
    BLIK = 'blik'
    BOLETO = 'boleto'
    CARD = 'card'
    CARD_PRESENT = 'card_present'
    CASHAPP = 'cashapp'
    CRYPTO = 'crypto'
    CUSTOM = 'custom'
    CUSTOMER_BALANCE = 'customer_balance'
    EPS = 'eps'
    FPX = 'fpx'
    GIROPAY = 'giropay'
    GRABPAY = 'grabpay'
    IDEAL = 'ideal'
    INTERAC_PRESENT = 'interac_present'
    KAKAO_PAY = 'kakao_pay'
    KLARNA = 'klarna'
    KONBINI = 'konbini'
    KR_CARD = 'kr_card'
    LINK = 'link'
    MB_WAY = 'mb_way'
    MOBILEPAY = 'mobilepay'
    MULTIBANCO = 'multibanco'
    NAVER_PAY = 'naver_pay'
    NZ_BANK_ACCOUNT = 'nz_bank_account'
    OXXO = 'oxxo'
    P24 = 'p24'
    PAY_BY_BANK = 'pay_by_bank'
    PAYCO = 'payco'
    PAYNOW = 'paynow'
    PAYPAL = 'paypal'
    PAYPAY = 'paypay'
    PAYTO = 'payto'
    PIX = 'pix'
    PROMPTPAY = 'promptpay'
    REVOLUT_PAY = 'revolut_pay'
    SAMSUNG_PAY = 'samsung_pay'
    SATISPAY = 'satispay'
    SCALAPAY = 'scalapay'
    SEPA_DEBIT = 'sepa_debit'
    SEQURA = 'sequra'
    SOFORT = 'sofort'
    SUNBIT = 'sunbit'
    SWISH = 'swish'
    TWINT = 'twint'
    UPI = 'upi'
    US_BANK_ACCOUNT = 'us_bank_account'
    WECHAT_PAY = 'wechat_pay'
    ZIP = 'zip'


class CardWalletType(Enum):
    AMEX_EXPRESS_CHECKOUT = 'amex_express_checkout'
    APPLE_PAY = 'apple_pay'
    GOOGLE_PAY = 'google_pay'
    LINK = 'link'
    MASTERPASS = 'masterpass'
    SAMSUNG_PAY = 'samsung_pay'
    VISA_CHECKOUT = 'visa_checkout'


class RegulatedStatus(Enum):
    REGULATED = 'regulated'
    UNREGULATED = 'unregulated'


class AdviceCode(Enum):
    CONFIRM_CARD_DATA = 'confirm_card_data'
    DO_NOT_TRY_AGAIN = 'do_not_try_again'
    TRY_AGAIN_LATER = 'try_again_later'


@dataclass(kw_only=True)
class ListObject(Generic[T]):
    object: Literal['list']
    data: list[T]
    has_more: bool
    url: str


@dataclass(kw_only=True)
class Address:
    city: str | None = None
    country: str | None = None
    line1: str | None = None
    line2: str | None = None
    postal_code: str | None = None
    state: str | None = None


@dataclass(kw_only=True)
class Shipping:
    # spec requires address/name, fixtures send `{}`
    address: Address | None = None
    carrier: str | None = None
    name: str | None = None
    phone: str | None = None
    tracking_number: str | None = None


@dataclass(kw_only=True)
class BillingDetails:
    address: Address | None = None
    email: str | None = None
    name: str | None = None
    phone: str | None = None
    tax_id: str | None = None


@dataclass(kw_only=True)
class AccountRef:
    id: str
    object: Literal['account']


@dataclass(kw_only=True)
class Enabled:
    enabled: bool


@dataclass(kw_only=True)
class ApiError:
    type: ApiErrorType
    code: str | None = None
    decline_code: str | None = None
    doc_url: str | None = None
    message: str | None = None
    param: str | None = None


@dataclass(kw_only=True)
class DeletedCustomer:
    deleted: Literal[True]
    id: str
    object: Literal['customer']


@dataclass(kw_only=True)
class DeletedProduct:
    deleted: Literal[True]
    id: str
    object: Literal['product']


@dataclass(kw_only=True)
class DiscountSource:
    type: Literal['coupon']
    coupon: str | None = None  # expandable to coupon (not modeled)


@dataclass(kw_only=True)
class Discount:
    id: str
    object: Literal['discount']
    start: int
    source: DiscountSource
    checkout_session: str | None = None
    customer: 'Customer | DeletedCustomer | str | None' = None
    customer_account: str | None = None
    end: int | None = None
    invoice: str | None = None
    invoice_item: str | None = None
    promotion_code: str | None = None
    subscription: str | None = None
    subscription_item: str | None = None


@dataclass(kw_only=True)
class InvoiceRenderingOptions:
    amount_tax_display: str | None = None
    template: str | None = None


@dataclass(kw_only=True)
class CustomField:
    name: str
    value: str


@dataclass(kw_only=True)
class InvoiceSettingCustomerSetting:
    custom_fields: list[CustomField] | None = None
    default_payment_method: 'PaymentMethod | str | None' = None
    footer: str | None = None
    rendering_options: InvoiceRenderingOptions | None = None


@dataclass(kw_only=True)
class Customer:
    id: str
    object: Literal['customer']
    created: int
    livemode: bool
    address: Address | None = None
    balance: int | None = None
    currency: str | None = None
    customer_account: str | None = None
    default_source: str | None = None  # expandable to bank_account/card/source (not modeled)
    delinquent: bool | None = None
    description: str | None = None
    discount: Discount | None = None
    email: str | None = None
    invoice_prefix: str | None = None
    invoice_settings: InvoiceSettingCustomerSetting | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    name: str | None = None
    next_invoice_sequence: int | None = None
    phone: str | None = None
    preferred_locales: list[str] | None = None
    shipping: Shipping | None = None
    tax_exempt: TaxExempt | None = None
    test_clock: str | None = None


@dataclass(kw_only=True)
class CardChecks:
    address_line1_check: str | None = None
    address_postal_code_check: str | None = None
    cvc_check: str | None = None


@dataclass(kw_only=True)
class CardWallet:
    type: CardWalletType
    dynamic_last4: str | None = None


@dataclass(kw_only=True)
class CardNetworks:
    available: list[str]
    preferred: str | None = None


@dataclass(kw_only=True)
class ThreeDSecureUsage:
    supported: bool


@dataclass(kw_only=True)
class PaymentMethodCard:
    brand: str
    exp_month: int
    exp_year: int
    funding: str
    last4: str
    checks: CardChecks | None = None
    country: str | None = None
    display_brand: str | None = None
    fingerprint: str | None = None
    networks: CardNetworks | None = None
    regulated_status: RegulatedStatus | None = None
    three_d_secure_usage: ThreeDSecureUsage | None = None
    wallet: CardWallet | None = None


@dataclass(kw_only=True)
class PaymentMethod:
    id: str
    object: Literal['payment_method']
    billing_details: BillingDetails
    created: int
    livemode: bool
    type: PaymentMethodType
    allow_redisplay: AllowRedisplay | None = None
    card: PaymentMethodCard | None = None
    customer: 'Customer | str | None' = None
    customer_account: str | None = None
    metadata: dict[str, str] | None = None


@dataclass(kw_only=True)
class PaymentMethodDetailsCard:
    exp_month: int
    exp_year: int
    amount_authorized: int | None = None
    authorization_code: str | None = None
    brand: str | None = None
    checks: CardChecks | None = None
    country: str | None = None
    electronic_commerce_indicator: str | None = None
    fingerprint: str | None = None
    funding: str | None = None
    last4: str | None = None
    mandate: str | None = None
    network: str | None = None
    network_transaction_id: str | None = None
    regulated_status: RegulatedStatus | None = None
    transaction_link_id: str | None = None
    wallet: CardWallet | None = None


@dataclass(kw_only=True)
class PaymentMethodDetails:
    type: str
    card: PaymentMethodDetailsCard | None = None


@dataclass(kw_only=True)
class ChargeOutcome:
    type: str
    advice_code: AdviceCode | None = None
    network_advice_code: str | None = None
    network_decline_code: str | None = None
    network_status: str | None = None
    reason: str | None = None
    risk_level: str | None = None
    risk_score: int | None = None
    seller_message: str | None = None


@dataclass(kw_only=True)
class FraudDetails:
    stripe_report: str | None = None
    user_report: str | None = None


@dataclass(kw_only=True)
class TransferData:
    destination: AccountRef | str
    amount: int | None = None


@dataclass(kw_only=True)
class Charge:
    id: str
    object: Literal['charge']
    amount: int
    amount_captured: int
    amount_refunded: int
    billing_details: BillingDetails
    captured: bool
    created: int
    currency: str
    disputed: bool
    livemode: bool
    metadata: dict[str, str]
    paid: bool
    refunded: bool
    status: ChargeStatus
    application: str | None = None
    application_fee: str | None = None
    application_fee_amount: int | None = None
    balance_transaction: 'BalanceTransaction | str | None' = None
    calculated_statement_descriptor: str | None = None
    customer: Customer | DeletedCustomer | str | None = None
    description: str | None = None
    failure_balance_transaction: 'BalanceTransaction | str | None' = None
    failure_code: str | None = None
    failure_message: str | None = None
    fraud_details: FraudDetails | None = None
    on_behalf_of: AccountRef | str | None = None
    outcome: ChargeOutcome | None = None
    payment_intent: 'PaymentIntent | str | None' = None
    payment_method: str | None = None
    payment_method_details: PaymentMethodDetails | None = None
    receipt_email: str | None = None
    receipt_number: str | None = None
    receipt_url: str | None = None
    review: str | None = None
    shipping: Shipping | None = None
    source_transfer: str | None = None
    statement_descriptor: str | None = None
    statement_descriptor_suffix: str | None = None
    transfer_data: TransferData | None = None
    transfer_group: str | None = None


@dataclass(kw_only=True)
class Fee:
    amount: int
    currency: str
    type: str
    application: str | None = None
    description: str | None = None


@dataclass(kw_only=True)
class BalanceTransaction:
    id: str
    object: Literal['balance_transaction']
    amount: int
    available_on: int
    created: int
    currency: str
    fee: int
    fee_details: list[Fee]
    net: int
    reporting_category: str
    status: str
    type: BalanceTransactionType
    balance_type: BalanceType | None = None
    description: str | None = None
    exchange_rate: float | None = None
    source: Charge | str | None = None  # expandable to ~20 resource types; charge is the one modeled


@dataclass(kw_only=True)
class AutomaticPaymentMethods:
    enabled: bool
    allow_redirects: str | None = None


@dataclass(kw_only=True)
class PaymentIntent:
    id: str
    object: Literal['payment_intent']
    created: int
    livemode: bool
    status: PaymentIntentStatus
    amount: int
    amount_capturable: int
    amount_received: int
    capture_method: CaptureMethod
    confirmation_method: ConfirmationMethod
    currency: str
    payment_method_types: list[str]
    allowed_payment_method_types: list[str] | None = None
    application: str | None = None
    application_fee_amount: int | None = None
    automatic_payment_methods: AutomaticPaymentMethods | None = None
    canceled_at: int | None = None
    cancellation_reason: PaymentIntentCancellationReason | None = None
    client_secret: str | None = None
    customer: Customer | DeletedCustomer | str | None = None
    customer_account: str | None = None
    description: str | None = None
    excluded_payment_method_types: list[str] | None = None
    last_payment_error: ApiError | None = None
    latest_charge: Charge | str | None = None
    managed_payments: Enabled | None = None
    metadata: dict[str, str] = field(default_factory=dict)
    on_behalf_of: AccountRef | str | None = None
    payment_method: PaymentMethod | str | None = None
    payment_record: str | None = None
    receipt_email: str | None = None
    review: str | None = None
    setup_future_usage: SetupFutureUsage | None = None
    shipping: Shipping | None = None
    statement_descriptor: str | None = None
    statement_descriptor_suffix: str | None = None
    transfer_data: TransferData | None = None
    transfer_group: str | None = None


@dataclass(kw_only=True)
class PackageDimensions:
    height: float
    length: float
    weight: float
    width: float


@dataclass(kw_only=True)
class MarketingFeature:
    name: str | None = None


@dataclass(kw_only=True)
class ProductTaxDetails:
    performance_location: str | None = None
    tax_code: str | None = None


@dataclass(kw_only=True)
class Product:
    id: str
    object: Literal['product']
    active: bool
    created: int
    images: list[str]
    livemode: bool
    marketing_features: list[MarketingFeature]
    metadata: dict[str, str]
    name: str
    updated: int
    default_price: 'Price | str | None' = None
    description: str | None = None
    package_dimensions: PackageDimensions | None = None
    shippable: bool | None = None
    statement_descriptor: str | None = None
    tax_code: str | None = None
    tax_details: ProductTaxDetails | None = None
    unit_label: str | None = None
    url: str | None = None


@dataclass(kw_only=True)
class CustomUnitAmount:
    maximum: int | None = None
    minimum: int | None = None
    preset: int | None = None


@dataclass(kw_only=True)
class Recurring:
    interval: Interval
    interval_count: int
    usage_type: UsageType
    meter: str | None = None


@dataclass(kw_only=True)
class TransformQuantity:
    divide_by: int
    round: Rounding


@dataclass(kw_only=True)
class Price:
    id: str
    object: Literal['price']
    active: bool
    billing_scheme: BillingScheme
    created: int
    currency: str
    livemode: bool
    metadata: dict[str, str]
    product: Product | DeletedProduct | str
    type: PriceType
    custom_unit_amount: CustomUnitAmount | None = None
    lookup_key: str | None = None
    nickname: str | None = None
    recurring: Recurring | None = None
    tax_behavior: TaxBehavior | None = None
    tiers_mode: TiersMode | None = None
    transform_quantity: TransformQuantity | None = None
    unit_amount: int | None = None
    unit_amount_decimal: Decimal | None = None
