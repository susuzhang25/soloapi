from gateway.api.schemas import ProviderRef
from ninja import Schema
from pydantic import Field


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
    is_active: bool = False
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


class ModelPricingBatchStatusIn(Schema):
    model_ids: list[str]
    is_active: bool


class BatchStatusResult(Schema):
    updated: int


class SyncResult(Schema):
    message: str
    created: int


class ProductCreateIn(Schema):
    name: str
    slug: str
    type: str = "app"
    description: str = ""
    source: str = "custom"
    fullstack_platform: str = ""
    enabled_capabilities: dict[str, bool] = {}
    database_option: dict | None = None
    database_service_id: str | None = None
    external_service: dict | None = None
    github_repository_url: str = ""


class ProductPatchIn(Schema):
    name: str | None = None
    slug: str | None = None
    description: str | None = None
    type: str | None = None
    status: str | None = None


class ProductCapabilitiesPatchIn(Schema):
    enabled_capabilities: dict[str, bool]


class ProductDeploymentBindingIn(Schema):
    deployment_integration_id: str
    environment: str = "production"
    component_type: str = "backend"
    name: str = ""
    url: str = ""
    status: str = "unknown"
    notes: str = ""
    metadata: dict = {}


class ProductDeploymentBindingPatchIn(Schema):
    deployment_integration_id: str | None = None
    environment: str | None = None
    component_type: str | None = None
    name: str | None = None
    url: str | None = None
    status: str | None = None
    notes: str | None = None
    metadata: dict | None = None


class ProductUserPatchIn(Schema):
    status: str


class ProductUserAddIn(Schema):
    account_id: str | None = None
    email: str | None = None
    display_name: str | None = None


class ProductUserPasswordResetIn(Schema):
    new_password: str


class ProductUserBalanceAdjustIn(Schema):
    amount: str
    description: str = ""
    reference_id: str = ""


class ProductModelsPatchIn(Schema):
    model_access_mode: str = "inherit"
    inherit_platform_models: bool = True
    include_virtual_models: bool = True
    enabled_model_ids: list[str] = []
    disabled_model_ids: list[str] = []
    default_model_id: str = "auto"
    user_selectable_model_ids: list[str] = []
    step_defaults: dict[str, str] = {}
    user_selection_scope: str = "final_answer_only"
    user_selection_strictness: str = "strict"
    allow_fallback: bool = True
    fallback_model_id: str = ""
    max_credits_per_call: str | None = None


class ProductPaymentPatchIn(Schema):
    inherit_platform_payment: bool = True
    enabled_payment_providers: list[str] = []
    disabled_payment_providers: list[str] = []


class ProductBillingPatchIn(Schema):
    inherit_platform_plans: bool = True
    enabled_platform_plan_codes: list[str] = []
    disabled_platform_plan_codes: list[str] = []
    subscription_credit_multiplier: str = "1"
    inherit_platform_packages: bool = True
    enabled_platform_package_ids: list[str] = []
    disabled_platform_package_ids: list[str] = []


class ProductDomainCreateIn(Schema):
    domain: str = ""
    subdomain_prefix: str = ""
    base_domain: str = ""
    domain_type: str = "platform_subdomain"
    deployment_integration_id: str | None = None
    is_primary: bool = True


class ProductDomainPatchIn(Schema):
    status: str | None = None
    is_primary: bool | None = None


class ProductLoginProviderIn(Schema):
    enabled: bool = False


class ProductLoginSettingsIn(Schema):
    email_login_enabled: bool = True
    email_registration_enabled: bool = True
    email_code_login_enabled: bool = True
    google: ProductLoginProviderIn = ProductLoginProviderIn()
    github: ProductLoginProviderIn = ProductLoginProviderIn()


class CapabilityUpdateIn(Schema):
    enabled: bool
    config: dict = {}


class ApiKeyCreateIn(Schema):
    name: str
    daily_limit_usd: str = ""


class ProductConfigVersionCreateIn(Schema):
    name: str = Field(default="", max_length=160)


class ProductReleaseCreateIn(Schema):
    version: str = Field(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z][0-9A-Za-z._-]*$")
    config_version_id: str
    code_ref_type: str = Field(default="manual", max_length=32)
    code_ref: str = Field(default="", max_length=255)
    release_notes: str = ""


class ProductReleaseRollbackIn(Schema):
    target_release_id: str
