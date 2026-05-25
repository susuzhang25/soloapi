"""Pydantic schemas shared across API sub-modules."""

from typing import Optional
from ninja import Schema, Field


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
    provider_type: Optional[str] = None
    app_type: Optional[str] = None
    api_key: Optional[str] = None
    api_key_header: Optional[str] = None
    base_url: Optional[str] = None
    openai_url: Optional[str] = None
    anthropic_url: Optional[str] = None
    default_model: Optional[str] = None
    supported_models: Optional[list[str]] = None
    category: Optional[str] = None
    website_url: Optional[str] = None
    cost_multiplier: Optional[str] = None
    limit_daily_usd: Optional[str] = None
    limit_monthly_usd: Optional[str] = None
    is_enabled: bool = True
    in_failover_queue: bool = False
    weight: int = 100
    config: Optional[dict] = None
    created_at: Optional[int] = None
    updated_at: Optional[int] = None

class ProviderCreateIn(Schema):
    name: str
    provider_type: str = "custom"
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    openai_url: Optional[str] = None
    anthropic_url: Optional[str] = None
    default_model: Optional[str] = None
    supported_models: list[str] = []
    category: Optional[str] = None
    weight: int = 100
    config: dict = {}
    model_mappings: dict[str, str] = {}

class ProviderUpdateIn(Schema):
    name: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    openai_url: Optional[str] = None
    anthropic_url: Optional[str] = None
    default_model: Optional[str] = None
    supported_models: Optional[list[str]] = None
    weight: Optional[int] = None
    cost_multiplier: Optional[float] = None
    limit_daily_usd: Optional[float] = None
    limit_monthly_usd: Optional[float] = None
    in_failover_queue: Optional[bool] = None
    config: Optional[dict] = None
    model_mappings: Optional[dict[str, str]] = None

class ProviderKeyOut(Schema):
    id: str
    provider_id: str
    name: Optional[str] = None
    key_preview: str = ""
    is_active: bool = True
    in_cooldown: bool = False
    total_requests: int = 0
    total_errors: int = 0
    last_used_at: Optional[int] = None
    last_error: Optional[str] = None
    weight: int = 100
    notes: Optional[str] = None
    created_at: Optional[int] = None

class ProviderKeyIn(Schema):
    provider_id: str
    name: str = ""
    api_key: str
    weight: int = 100

class TestResult(Schema):
    success: bool
    status_code: int = 0
    latency_ms: int = 0
    model: str = ""
    message: Optional[str] = None

class ProviderHealthOut(Schema):
    id: str
    name: str
    is_enabled: bool
    status: str = "unknown"
    circuit_breaker: dict = {}
    keys: dict = {}
    last_probe: Optional[dict] = None

class HealthResponse(Schema):
    providers: list[ProviderHealthOut]


# ── Users ────────────────────────────────────────────────────────────────────

class UserOut(Schema):
    id: str
    username: str
    display_name: Optional[str] = None
    email: Optional[str] = None
    role: str = "user"
    status: str = "active"
    balance: str = "0"
    notes: Optional[str] = None
    created_at: Optional[int] = None
    updated_at: Optional[int] = None
    last_login_at: Optional[int] = None

class UserCreateIn(Schema):
    username: str
    display_name: str = ""
    email: str = ""
    role: str = "user"
    notes: str = ""
    password: str = ""

class UserUpdateIn(Schema):
    display_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None

class BalanceIn(Schema):
    amount: str
    description: str = ""


class RequestQuotaIn(Schema):
    model_scope: str
    total_count: int
    starts_at: Optional[int] = None
    expires_at: Optional[int] = None
    notes: str = ""


class RequestQuotaOut(Schema):
    id: str
    user_id: str
    model_scope: str
    total_count: int
    used_count: int
    remaining_count: int
    starts_at: Optional[int] = None
    expires_at: Optional[int] = None
    status: str = "active"
    notes: Optional[str] = None
    created_at: Optional[int] = None
    updated_at: Optional[int] = None


class TransactionOut(Schema):
    id: str
    type: str
    amount: str
    payment_amount: str = "0"
    payment_currency: str = ""
    base_amount_usd: str = "0"
    exchange_rate: str = "1"
    payment_provider: Optional[str] = None
    payment_status: Optional[str] = None
    balance_before: str
    balance_after: str
    description: Optional[str] = None
    created_at: Optional[int] = None

class ResetPasswordIn(Schema):
    new_password: str


# ── Request Logs ─────────────────────────────────────────────────────────────

class RequestLogOut(Schema):
    id: int
    request_id: Optional[str] = None
    provider_id: Optional[str] = None
    provider_name: Optional[str] = None
    api_key_name: Optional[str] = None
    api_key_id: Optional[str] = None
    user_id: Optional[str] = None
    app_type: Optional[str] = None
    model: Optional[str] = None
    request_model: Optional[str] = None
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
    charge_mode: Optional[str] = None
    charged_credits: str = "0"
    charged_quota_id: Optional[str] = None
    quota_count_before: Optional[int] = None
    quota_count_after: Optional[int] = None
    credit_balance_before: Optional[str] = None
    credit_balance_after: Optional[str] = None
    is_refunded: bool = False
    latency_ms: Optional[int] = None
    first_token_ms: Optional[int] = None
    status_code: int = 0
    error_message: Optional[str] = None
    error_type: Optional[str] = None
    is_streaming: bool = False
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None
    session_id: Optional[str] = None
    created_at: int = 0
    completed_at: Optional[int] = None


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
    context_length: Optional[int] = None
    max_output_tokens: Optional[int] = None
    supports_streaming: bool = True
    supports_vision: bool = False
    supports_function_calling: bool = False
    supports_json_mode: bool = False
    is_active: bool = True
    updated_at: int = 0
    providers: list[ProviderRef] = []

class ModelPricingUpdateIn(Schema):
    display_name: Optional[str] = None
    input_cost_per_million: Optional[str] = None
    output_cost_per_million: Optional[str] = None
    cache_read_cost_per_million: Optional[str] = None
    cache_creation_cost_per_million: Optional[str] = None
    fixed_request_cost_usd: Optional[str] = None
    usd_cny_rate: Optional[str] = None
    cost_buffer: Optional[str] = None
    markup: Optional[str] = None
    credits_per_cny: Optional[str] = None
    min_charge_credits: Optional[str] = None
    request_quota_supported: Optional[bool] = None
    context_length: Optional[int] = None
    max_output_tokens: Optional[int] = None
    supports_streaming: Optional[bool] = None
    supports_vision: Optional[bool] = None
    supports_function_calling: Optional[bool] = None
    supports_json_mode: Optional[bool] = None
    is_active: Optional[bool] = None

class SyncResult(Schema):
    message: str
    created: int


# ── Backup ───────────────────────────────────────────────────────────────────

class BackupStatusOut(Schema):
    running: bool = False
    frequency: str = "weekly"
    last_backup_at: Optional[int] = None
    next_backup_at: Optional[int] = None

class BackupRecordOut(Schema):
    filename: str
    size_bytes: int
    created_at: int

class BackupCreatedOut(Schema):
    filename: str
    size_bytes: int
    created_at: int
    reason: str = ""

class BackupRestoreOut(Schema):
    filename: str
    restored_at: int
    safety_backup: Optional[BackupCreatedOut] = None


# ── User Portal ──────────────────────────────────────────────────────────────

class UserApiKeyOut(Schema):
    id: str
    name: Optional[str] = None
    key_prefix: Optional[str] = None
    key_value: Optional[str] = None
    is_active: bool = True
    expires_at: Optional[int] = None
    daily_limit_usd: Optional[str] = None
    total_requests: int = 0
    total_cost_usd: str = "0"
    created_at: Optional[int] = None
    last_used_at: Optional[int] = None

class UserApiKeyCreatedOut(Schema):
    id: str
    name: Optional[str] = None
    key_prefix: Optional[str] = None
    key_value: Optional[str] = None
    is_active: bool = True
    expires_at: Optional[int] = None
    daily_limit_usd: Optional[str] = None
    total_requests: int = 0
    total_cost_usd: str = "0"
    created_at: Optional[int] = None
    last_used_at: Optional[int] = None
    raw_key: str

class UserRequestLogOut(Schema):
    id: int
    provider_id: Optional[str] = None
    provider_name: Optional[str] = None
    api_key_name: Optional[str] = None
    model: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost_usd: str = "0"
    charge_mode: Optional[str] = None
    charged_credits: str = "0"
    quota_count_before: Optional[int] = None
    quota_count_after: Optional[int] = None
    latency_ms: Optional[int] = None
    status_code: int = 0
    error_message: Optional[str] = None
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
    context_length: Optional[int] = None
    max_output_tokens: Optional[int] = None
    supports_streaming: bool = True
    supports_vision: bool = False
    supports_function_calling: bool = False
    supports_json_mode: bool = False
    is_active: bool = True
    providers: list[UserModelProvider] = []

class UserDashboardOut(Schema):
    balance: float = 0
    active_api_keys: int = 0
    today: PeriodStats = Field(default_factory=PeriodStats)
    total: PeriodStats = Field(default_factory=PeriodStats)

class UserProfileOut(Schema):
    id: str
    username: str
    email: Optional[str] = None
    display_name: str = ""
    role: str = "user"
    status: str = "active"
    balance: str = "0"
    notes: Optional[str] = None
    created_at: Optional[int] = None
    last_login_at: Optional[int] = None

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
    updated_at: str = ""


class GatewaySettingsIn(Schema):
    thinking_mode: Optional[str] = None
    provider_selection_mode: Optional[str] = None
    provider_cache_enabled: Optional[bool] = None
    provider_cache_ttl: Optional[int] = None
    max_provider_attempts: Optional[int] = None
    max_key_attempts_per_provider: Optional[int] = None
    failover_enabled: Optional[bool] = None
    failover_max_attempts: Optional[int] = None
    request_timeout: Optional[int] = None
    stream_timeout: Optional[int] = None
    upstream_connect_timeout: Optional[int] = None
    cb_failure_threshold: Optional[int] = None
    cb_recovery_timeout: Optional[int] = None
    cooldown_auth_error: Optional[int] = None
    cooldown_rate_limit: Optional[int] = None
    cooldown_server_error: Optional[int] = None
    cooldown_quota_exhausted: Optional[int] = None
    cooldown_timeout: Optional[int] = None
    prompt_caching_enabled: Optional[bool] = None
    max_tokens_cap: Optional[int] = None
    default_max_tokens: Optional[int] = None
    log_level: Optional[str] = None
    request_trace_enabled: Optional[bool] = None
    log_request_body: Optional[bool] = None
