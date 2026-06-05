"""Pydantic schemas shared across API sub-modules."""

import uuid

from ninja import Field, Schema

# ── Auth ─────────────────────────────────────────────────────────────────────


class LoginIn(Schema):
    username: str
    password: str


class RegisterAdminIn(Schema):
    username: str
    password: str
    display_name: str = ""


class AuthOut(Schema):
    token: str
    role: str


# ── Shared ───────────────────────────────────────────────────────────────────


class PeriodStats(Schema):
    requests: int = 0
    success: int = 0
    errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    charged_credits: float = 0
    revenue_usd: float = 0
    gross_profit_usd: float = 0
    gross_margin: float = 0


# ── Providers ────────────────────────────────────────────────────────────────


class ProviderOut(Schema):
    id: str
    name: str
    provider_type: str | None = None
    app_type: str | None = None
    api_key: str | None = None
    api_key_header: str | None = None
    base_url: str | None = None
    openai_url: str | None = None
    anthropic_url: str | None = None
    default_model: str | None = None
    supported_models: list[str] | None = None
    category: str | None = None
    website_url: str | None = None
    cost_multiplier: str | None = None
    limit_daily_usd: str | None = None
    limit_monthly_usd: str | None = None
    is_enabled: bool = True
    in_failover_queue: bool = False
    weight: int = 100
    config: dict | None = None
    created_at: int | None = None
    updated_at: int | None = None


class ProviderCreateIn(Schema):
    name: str
    provider_type: str = "custom"
    api_key: str | None = None
    base_url: str | None = None
    openai_url: str | None = None
    anthropic_url: str | None = None
    default_model: str | None = None
    supported_models: list[str] = []
    category: str | None = None
    weight: int = 100
    config: dict = {}
    model_mappings: dict[str, str] = {}


class ProviderUpdateIn(Schema):
    name: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    openai_url: str | None = None
    anthropic_url: str | None = None
    default_model: str | None = None
    supported_models: list[str] | None = None
    category: str | None = None
    weight: int | None = None
    cost_multiplier: float | None = None
    limit_daily_usd: float | None = None
    limit_monthly_usd: float | None = None
    in_failover_queue: bool | None = None
    config: dict | None = None
    model_mappings: dict[str, str] | None = None


class ProviderKeyOut(Schema):
    id: str
    provider_id: str
    name: str | None = None
    key_preview: str = ""
    is_active: bool = True
    in_cooldown: bool = False
    total_requests: int = 0
    total_errors: int = 0
    last_used_at: int | None = None
    last_error: str | None = None
    weight: int = 100
    notes: str | None = None
    created_at: int | None = None


class ProviderKeyIn(Schema):
    provider_id: str
    name: str = ""
    api_key: str
    weight: int = 100


class VirtualModelCandidateOut(Schema):
    id: str
    virtual_model_id: str
    target_model: str
    provider_id: str | None = None
    provider_name: str | None = None
    weight: int = 100
    quality_score: str = "50.00"
    min_context_length: int | None = None
    supports_vision: bool | None = None
    supports_function_calling: bool | None = None
    supports_json_mode: bool | None = None
    is_active: bool = True
    sort_order: int = 0
    notes: str | None = None
    created_at: int | None = None
    updated_at: int | None = None


class VirtualModelOut(Schema):
    id: str
    model_id: str
    display_name: str = ""
    mode: str = "auto"
    pricing_policy: str = "alias"
    expose_to_users: bool = True
    is_active: bool = True
    config: dict = {}
    notes: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
    candidates: list[VirtualModelCandidateOut] = []


class VirtualModelCreateIn(Schema):
    model_id: str
    display_name: str = ""
    mode: str = "auto"
    pricing_policy: str = "alias"
    expose_to_users: bool = True
    is_active: bool = True
    config: dict = {}
    notes: str = ""


class VirtualModelUpdateIn(Schema):
    display_name: str | None = None
    mode: str | None = None
    pricing_policy: str | None = None
    expose_to_users: bool | None = None
    is_active: bool | None = None
    config: dict | None = None
    notes: str | None = None


class VirtualModelCandidateIn(Schema):
    target_model: str
    provider_id: str | None = None
    weight: int = 100
    quality_score: str = "50.00"
    min_context_length: int | None = None
    supports_vision: bool | None = None
    supports_function_calling: bool | None = None
    supports_json_mode: bool | None = None
    is_active: bool = True
    sort_order: int = 0
    notes: str = ""


class TestResult(Schema):
    success: bool
    status_code: int = 0
    latency_ms: int = 0
    model: str = ""
    message: str | None = None


class ProviderHealthOut(Schema):
    id: str
    name: str
    is_enabled: bool
    status: str = "unknown"
    circuit_breaker: dict = {}
    keys: dict = {}
    last_probe: dict | None = None


class HealthResponse(Schema):
    providers: list[ProviderHealthOut]


# ── Users ────────────────────────────────────────────────────────────────────


class UserOut(Schema):
    id: str
    username: str
    display_name: str | None = None
    email: str | None = None
    role: str = "user"
    status: str = "active"
    balance: str = "0"
    notes: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
    last_login_at: int | None = None


class UserCreateIn(Schema):
    username: str
    display_name: str = ""
    email: str = ""
    role: str = "user"
    notes: str = ""
    password: str = ""


class UserUpdateIn(Schema):
    display_name: str | None = None
    email: str | None = None
    role: str | None = None
    notes: str | None = None
    status: str | None = None


class BalanceIn(Schema):
    amount: str
    description: str = ""
    reference_id: str = ""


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


class CreditPackageIn(Schema):
    name: str
    description: str = ""
    package_type: str = "credit"
    price_amount: str = "0"
    price_currency: str = "CNY"
    credit_amount: str = "0"
    request_count: int = 0
    model_scope: str = "*"
    valid_days: int | None = None
    is_active: bool = True
    sort_order: int = 0


class CreditPackageOut(Schema):
    id: str
    name: str
    description: str = ""
    package_type: str
    price_amount: str
    price_currency: str
    credit_amount: str
    request_count: int
    model_scope: str
    valid_days: int | None = None
    is_active: bool
    sort_order: int
    created_at: int | None = None
    updated_at: int | None = None


class RechargeOrderCreateIn(Schema):
    package_id: uuid.UUID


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


class TransactionOut(Schema):
    id: str
    type: str
    amount: str
    payment_amount: str = "0"
    payment_currency: str = ""
    base_amount_usd: str = "0"
    exchange_rate: str = "1"
    payment_provider: str | None = None
    payment_status: str | None = None
    balance_before: str
    balance_after: str
    description: str | None = None
    created_at: int | None = None


class ResetPasswordIn(Schema):
    new_password: str


# ── Request Logs ─────────────────────────────────────────────────────────────


class RequestLogOut(Schema):
    id: int
    request_id: str | None = None
    provider_id: str | None = None
    provider_name: str | None = None
    api_key_name: str | None = None
    api_key_id: str | None = None
    user_id: str | None = None
    app_type: str | None = None
    model: str | None = None
    request_model: str | None = None
    requested_model: str | None = None
    resolved_model: str | None = None
    routing_mode: str | None = None
    routing_metadata: dict = {}
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    input_cost_usd: str = "0"
    output_cost_usd: str = "0"
    cache_read_cost_usd: str = "0"
    cache_creation_cost_usd: str = "0"
    total_cost_usd: str = "0"
    revenue_amount_usd: str = "0"
    gross_profit_usd: str = "0"
    cost_multiplier: str = "1"
    charge_mode: str | None = None
    charged_credits: str = "0"
    charged_quota_id: str | None = None
    quota_count_before: int | None = None
    quota_count_after: int | None = None
    credit_balance_before: str | None = None
    credit_balance_after: str | None = None
    is_refunded: bool = False
    latency_ms: int | None = None
    first_token_ms: int | None = None
    status_code: int = 0
    error_message: str | None = None
    error_type: str | None = None
    is_streaming: bool = False
    client_ip: str | None = None
    user_agent: str | None = None
    session_id: str | None = None
    created_at: int = 0
    completed_at: int | None = None


# ── Model Pricing ────────────────────────────────────────────────────────────


class ProviderRef(Schema):
    id: str
    name: str


class ModelPricingOut(Schema):
    model_id: str
    display_name: str = ""
    input_cost_per_million: str = "0"
    output_cost_per_million: str = "0"
    cache_read_cost_per_million: str = "0"
    cache_creation_cost_per_million: str = "0"
    fixed_request_cost_usd: str = "0"
    usd_cny_rate: str = "7.2"
    cost_buffer: str = "1.2"
    markup: str = "2.0"
    credits_per_cny: str = "100"
    min_charge_credits: str = "0.01"
    request_quota_supported: bool = True
    context_length: int | None = None
    max_output_tokens: int | None = None
    supports_streaming: bool = True
    supports_vision: bool = False
    supports_function_calling: bool = False
    supports_json_mode: bool = False
    is_active: bool = True
    updated_at: int = 0
    providers: list[ProviderRef] = []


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


class SyncResult(Schema):
    message: str
    created: int


# ── Backup ───────────────────────────────────────────────────────────────────


class BackupR2SettingsIn(Schema):
    enabled: bool | None = None
    account_id: str | None = None
    bucket: str | None = None
    access_key_id: str | None = None
    secret_access_key: str | None = None
    endpoint_url: str | None = None
    prefix: str | None = None


class BackupR2SettingsOut(Schema):
    enabled: bool = False
    account_id: str = ""
    bucket: str = ""
    access_key_id: str = ""
    secret_access_key: str = ""
    endpoint_url: str = ""
    prefix: str = "soloapi-backups"
    last_upload_key: str = ""
    last_upload_at: int | None = None
    last_error: str = ""


class BackupR2TestOut(Schema):
    success: bool
    message: str
    key: str = ""


class BackupTargetSettingsIn(Schema):
    target: str | None = None
    cloudflare_integration_id: str | None = None
    server_integration_id: str | None = None
    server_directory: str | None = None


class BackupTargetSettingsOut(Schema):
    target: str = "local"
    cloudflare_integration_id: str = ""
    server_integration_id: str = ""
    server_directory: str = ""
    server_last_upload_path: str = ""
    server_last_upload_at: int | None = None
    server_last_error: str = ""


class BackupPlanIn(Schema):
    name: str | None = None
    enabled: bool | None = None
    target: str | None = None
    mode: str | None = None
    frequency: str | None = None
    cloudflare_integration_id: str | None = None
    server_integration_id: str | None = None
    server_directory: str | None = None
    r2_account_id: str | None = None
    r2_bucket: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: str | None = None
    r2_endpoint_url: str | None = None
    r2_prefix: str | None = None
    retention_count: int | None = None


class BackupPlanOut(Schema):
    id: str
    name: str = ""
    enabled: bool = True
    target: str = "local"
    mode: str = "auto"
    frequency: str = "weekly"
    cloudflare_integration_id: str = ""
    server_integration_id: str = ""
    server_directory: str = ""
    r2_account_id: str = ""
    r2_bucket: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_endpoint_url: str = ""
    r2_prefix: str = "soloapi-backups"
    r2_token_id: str = ""
    r2_token_name: str = ""
    retention_count: int = 7
    last_run_at: int | None = None
    last_success_at: int | None = None
    next_run_at: int | None = None
    last_upload_key: str = ""
    last_error: str = ""
    created_at: int | None = None
    updated_at: int | None = None


class BackupStatusOut(Schema):
    running: bool = False
    auto_enabled: bool = True
    frequency: str = "weekly"
    last_backup_at: int | None = None
    next_backup_at: int | None = None
    r2: BackupR2SettingsOut | None = None
    target: BackupTargetSettingsOut | None = None


class BackupRecordOut(Schema):
    id: str | None = None
    plan_id: str = ""
    filename: str
    size_bytes: int
    created_at: int | None = None
    reason: str = ""
    target: str = ""
    remote_uploaded: bool = False
    remote_key: str = ""
    remote_error: str = ""


class BackupCreatedOut(Schema):
    filename: str
    size_bytes: int
    created_at: int
    reason: str = ""
    remote_uploaded: bool = False
    remote_key: str | None = None
    remote_error: str | None = None


class BackupRestoreOut(Schema):
    filename: str
    restored_at: int
    safety_backup: BackupCreatedOut | None = None


# ── User Portal ──────────────────────────────────────────────────────────────


class UserApiKeyOut(Schema):
    id: str
    name: str | None = None
    key_prefix: str | None = None
    key_value: str | None = None
    is_active: bool = True
    expires_at: int | None = None
    daily_limit_usd: str | None = None
    total_requests: int = 0
    total_cost_usd: str = "0"
    created_at: int | None = None
    last_used_at: int | None = None


class UserApiKeyCreatedOut(Schema):
    id: str
    name: str | None = None
    key_prefix: str | None = None
    key_value: str | None = None
    is_active: bool = True
    expires_at: int | None = None
    daily_limit_usd: str | None = None
    total_requests: int = 0
    total_cost_usd: str = "0"
    created_at: int | None = None
    last_used_at: int | None = None
    raw_key: str


class UserRequestLogOut(Schema):
    id: int
    provider_id: str | None = None
    provider_name: str | None = None
    api_key_name: str | None = None
    model: str | None = None
    requested_model: str | None = None
    resolved_model: str | None = None
    routing_mode: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    total_cost_usd: str = "0"
    charge_mode: str | None = None
    charged_credits: str = "0"
    quota_count_before: int | None = None
    quota_count_after: int | None = None
    latency_ms: int | None = None
    status_code: int = 0
    error_message: str | None = None
    is_streaming: bool = False
    created_at: int = 0


class UserModelProvider(Schema):
    id: str
    name: str


class UserModelOut(Schema):
    model_id: str
    display_name: str = ""
    input_cost_per_million: str = "0"
    output_cost_per_million: str = "0"
    cache_read_cost_per_million: str = "0"
    cache_creation_cost_per_million: str = "0"
    context_length: int | None = None
    max_output_tokens: int | None = None
    supports_streaming: bool = True
    supports_vision: bool = False
    supports_function_calling: bool = False
    supports_json_mode: bool = False
    is_active: bool = True
    providers: list[UserModelProvider] = []


class UserDashboardOut(Schema):
    balance: str = "0"
    active_api_keys: int = 0
    today: PeriodStats = Field(default_factory=PeriodStats)
    total: PeriodStats = Field(default_factory=PeriodStats)


class UserProfileOut(Schema):
    id: str
    username: str
    email: str | None = None
    display_name: str = ""
    role: str = "user"
    status: str = "active"
    balance: str = "0"
    notes: str | None = None
    created_at: int | None = None
    last_login_at: int | None = None


class ChangePasswordIn(Schema):
    old_password: str
    new_password: str


# ── Gateway Settings ─────────────────────────────────────────────────────────


class GatewaySettingsOut(Schema):
    thinking_mode: str = "force_disable"
    provider_selection_mode: str = "load_balance"
    provider_cache_enabled: bool = True
    provider_cache_ttl: int = 30
    max_provider_attempts: int = 4
    max_key_attempts_per_provider: int = 3
    failover_enabled: bool = True
    failover_max_attempts: int = 3
    request_timeout: int = 120
    stream_timeout: int = 300
    upstream_connect_timeout: int = 10
    cb_failure_threshold: int = 5
    cb_recovery_timeout: int = 60
    cooldown_auth_error: int = 600
    cooldown_rate_limit: int = 30
    cooldown_server_error: int = 120
    cooldown_quota_exhausted: int = 3600
    cooldown_timeout: int = 60
    prompt_caching_enabled: bool = False
    max_tokens_cap: int = 4096
    default_max_tokens: int = 2048
    log_level: str = "INFO"
    request_trace_enabled: bool = True
    log_request_body: bool = False
    mbd_enabled: bool = False
    mbd_app_id: str = ""
    mbd_app_key: str = ""
    cdn_enabled: bool = False
    cdn_provider: str = "cloudflare"
    cdn_origin_host: str = ""
    cdn_primary_domain: str = "soloapi.cloud"
    cdn_wildcard_domain: str = "*.soloapi.cloud"
    updated_at: str = ""


class GatewaySettingsIn(Schema):
    thinking_mode: str | None = None
    provider_selection_mode: str | None = None
    provider_cache_enabled: bool | None = None
    provider_cache_ttl: int | None = None
    max_provider_attempts: int | None = None
    max_key_attempts_per_provider: int | None = None
    failover_enabled: bool | None = None
    failover_max_attempts: int | None = None
    request_timeout: int | None = None
    stream_timeout: int | None = None
    upstream_connect_timeout: int | None = None
    cb_failure_threshold: int | None = None
    cb_recovery_timeout: int | None = None
    cooldown_auth_error: int | None = None
    cooldown_rate_limit: int | None = None
    cooldown_server_error: int | None = None
    cooldown_quota_exhausted: int | None = None
    cooldown_timeout: int | None = None
    prompt_caching_enabled: bool | None = None
    max_tokens_cap: int | None = None
    default_max_tokens: int | None = None
    log_level: str | None = None
    request_trace_enabled: bool | None = None
    log_request_body: bool | None = None
    mbd_enabled: bool | None = None
    mbd_app_id: str | None = None
    mbd_app_key: str | None = None
    cdn_enabled: bool | None = None
    cdn_provider: str | None = None
    cdn_origin_host: str | None = None
    cdn_primary_domain: str | None = None
    cdn_wildcard_domain: str | None = None


class PayOrderIn(Schema):
    payway: str = "wx"
