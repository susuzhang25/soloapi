import uuid

from ninja import Schema


class CreditPackageIn(Schema):
    name: str
    description: str = ""
    package_type: str = "credit"
    price_amount: str = "0"
    price_currency: str = "CNY"
    payment_provider: str = "wx"
    credit_amount: str = "0"
    request_count: int = 0
    model_scope: str = "*"
    valid_days: int | None = None
    is_active: bool = True
    sort_order: int = 0


class CreditPackageOut(Schema):
    id: str
    workspace_product_id: str | None = None
    name: str
    description: str = ""
    package_type: str
    price_amount: str
    price_currency: str
    payment_provider: str = "wx"
    credit_amount: str
    request_count: int
    model_scope: str
    valid_days: int | None = None
    is_active: bool
    sort_order: int
    created_at: int | None = None
    updated_at: int | None = None
    paddle_price_id: str = ""


class PlanIn(Schema):
    slug: str = ""
    name: str = ""
    description: str = ""
    plan_code: str = ""
    monthly_credits: str = "0"
    billing_interval: str = "month"
    price_amount: str = "0"
    price_currency: str = "USD"
    is_active: bool = True
    sort_order: int = 0


class PlanOut(Schema):
    id: str
    workspace_product_id: str | None = None
    slug: str
    name: str
    description: str = ""
    plan_code: str = ""
    tier_name: str = ""
    benefits: list[str] = []
    badge: str = ""
    highlighted: bool = False
    annual_discount_percent: str = "0"
    activity_discount_percent: str = "0"
    auto_generated: bool = False
    monthly_credits: str
    base_monthly_credits: str = ""
    credit_multiplier: str = "1"
    billing_interval: str
    price_amount: str
    price_currency: str
    is_active: bool
    sort_order: int
    paddle_price_id: str = ""
    created_at: int | None = None
    updated_at: int | None = None


class MembershipTierIn(Schema):
    code: str
    name: str
    description: str = ""
    benefits: list[str] = []
    badge: str = ""
    highlighted: bool = False
    annual_discount_percent: str = "16.67"
    activity_discount_percent: str = "0"
    is_active: bool = True
    sort_order: int = 0


class MembershipTierOut(Schema):
    id: str
    code: str
    name: str
    description: str = ""
    benefits: list[str] = []
    badge: str = ""
    highlighted: bool = False
    annual_discount_percent: str
    activity_discount_percent: str
    is_active: bool
    sort_order: int
    created_at: int | None = None
    updated_at: int | None = None


class RechargeOrderCreateIn(Schema):
    package_id: uuid.UUID


class PaddleCheckoutIn(Schema):
    item_type: str = ""
    item_id: uuid.UUID | None = None
    price_id: str | None = None
    order_id: uuid.UUID | None = None


class PaddleCheckoutOut(Schema):
    price_id: str
    transaction_id: str = ""
    custom_data: dict
    client_token: str
    environment: str = "sandbox"


class RechargeOrderMarkPaidIn(Schema):
    payment_provider: str = "manual"
    payment_trade_no: str = ""


class RechargeOrderOut(Schema):
    id: str
    order_no: str
    user_id: str
    username: str | None = None
    package_id: str | None = None
    package_name: str
    package_type: str
    status: str
    price_amount: str
    price_currency: str
    credit_amount: str
    request_count: int
    model_scope: str | None = None
    valid_days: int | None = None
    payment_provider: str | None = None
    payment_trade_no: str | None = None
    paid_at: int | None = None
    granted_at: int | None = None
    expires_at: int | None = None
    created_at: int | None = None
    updated_at: int | None = None


class ModelPricingUpdateIn(Schema):
    display_name: str | None = None
    input_cost_per_million: str | None = None
    output_cost_per_million: str | None = None
    cache_read_cost_per_million: str | None = None
    cache_creation_cost_per_million: str | None = None
    fixed_request_cost_usd: str | None = None
    usd_cny_rate: str | None = None
    cost_buffer: str | None = None
    markup: str | None = None
    credits_per_cny: str | None = None
    min_charge_credits: str | None = None
    request_quota_supported: bool | None = None
    context_length: int | None = None
    max_output_tokens: int | None = None
    supports_streaming: bool | None = None
    supports_vision: bool | None = None
    supports_function_calling: bool | None = None
    supports_json_mode: bool | None = None
    is_active: bool | None = None


class RequestQuotaIn(Schema):
    model_scope: str
    total_count: int
    starts_at: int | None = None
    expires_at: int | None = None
    notes: str = ""


class RequestQuotaOut(Schema):
    id: str
    user_id: str
    model_scope: str
    total_count: int
    used_count: int
    remaining_count: int
    starts_at: int | None = None
    expires_at: int | None = None
    status: str = "active"
    notes: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
