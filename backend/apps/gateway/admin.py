from django.contrib import admin

from .models import (
    ApiKey,
    ModelMapping,
    ModelPricing,
    Provider,
    ProviderEndpoint,
    ProviderHealth,
    ProviderKey,
    RequestLog,
    Transaction,
    UsageDailyRollup,
    User,
    UserRequestQuota,
    VirtualModel,
    VirtualModelCandidate,
)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ["username", "display_name", "role", "status", "balance", "date_joined"]
    list_filter = ["role", "status"]
    search_fields = ["username", "display_name", "email"]
    readonly_fields = ["id", "date_joined", "last_login", "last_login_at"]


@admin.register(Provider)
class ProviderAdmin(admin.ModelAdmin):
    list_display = ["name", "provider_type", "app_type", "is_enabled", "weight", "created_at"]
    list_filter = ["provider_type", "app_type", "is_enabled", "category"]
    search_fields = ["name", "base_url"]
    readonly_fields = ["id", "created_at", "updated_at"]


@admin.register(ProviderKey)
class ProviderKeyAdmin(admin.ModelAdmin):
    list_display = ["name", "provider", "is_active", "total_requests", "total_errors", "created_at"]
    list_filter = ["is_active", "in_cooldown"]
    raw_id_fields = ["provider"]


@admin.register(ProviderEndpoint)
class ProviderEndpointAdmin(admin.ModelAdmin):
    list_display = ["name", "provider", "app_type", "region", "is_enabled"]
    list_filter = ["app_type", "is_enabled"]
    raw_id_fields = ["provider"]


@admin.register(ModelMapping)
class ModelMappingAdmin(admin.ModelAdmin):
    list_display = ["platform_model", "provider", "provider_model", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["platform_model", "provider_model"]
    raw_id_fields = ["provider"]


@admin.register(ModelPricing)
class ModelPricingAdmin(admin.ModelAdmin):
    list_display = ["model_id", "display_name", "input_cost_per_million", "output_cost_per_million", "is_active"]
    list_filter = ["is_active", "supports_vision", "supports_function_calling"]
    search_fields = ["model_id", "display_name"]


class VirtualModelCandidateInline(admin.TabularInline):
    model = VirtualModelCandidate
    extra = 0
    raw_id_fields = ["provider"]


@admin.register(VirtualModel)
class VirtualModelAdmin(admin.ModelAdmin):
    list_display = ["model_id", "display_name", "mode", "pricing_policy", "is_active", "expose_to_users"]
    list_filter = ["mode", "pricing_policy", "is_active", "expose_to_users"]
    search_fields = ["model_id", "display_name"]
    readonly_fields = ["id", "created_at", "updated_at"]
    inlines = [VirtualModelCandidateInline]


@admin.register(VirtualModelCandidate)
class VirtualModelCandidateAdmin(admin.ModelAdmin):
    list_display = ["virtual_model", "target_model", "provider", "weight", "quality_score", "is_active"]
    list_filter = ["is_active", "supports_vision", "supports_function_calling", "supports_json_mode"]
    search_fields = ["virtual_model__model_id", "target_model", "provider__name"]
    raw_id_fields = ["virtual_model", "provider"]


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    list_display = ["name", "key_prefix", "user", "is_active", "total_requests", "total_cost_usd", "created_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "key_prefix"]
    raw_id_fields = ["user", "provider"]


@admin.register(RequestLog)
class RequestLogAdmin(admin.ModelAdmin):
    list_display = [
        "request_id",
        "model",
        "provider",
        "status_code",
        "charge_mode",
        "charged_credits",
        "revenue_amount_usd",
        "total_cost_usd",
        "gross_profit_usd",
        "latency_ms",
        "created_at",
    ]
    list_filter = ["status_code", "app_type", "charge_mode", "is_streaming"]
    search_fields = ["request_id", "model", "requested_model", "resolved_model", "request_model"]
    raw_id_fields = ["provider", "api_key", "user", "charged_quota"]
    readonly_fields = ["created_at"]


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = [
        "user",
        "type",
        "amount",
        "payment_amount",
        "payment_currency",
        "base_amount_usd",
        "payment_provider",
        "payment_status",
        "balance_before",
        "balance_after",
        "created_at",
    ]
    list_filter = ["type", "payment_currency", "payment_provider", "payment_status"]
    raw_id_fields = ["user", "operator"]


@admin.register(UserRequestQuota)
class UserRequestQuotaAdmin(admin.ModelAdmin):
    list_display = ["user", "model_scope", "remaining_count", "total_count", "status", "expires_at", "created_at"]
    list_filter = ["status"]
    search_fields = ["user__username", "model_scope"]
    raw_id_fields = ["user"]


@admin.register(UsageDailyRollup)
class UsageDailyRollupAdmin(admin.ModelAdmin):
    list_display = ["date", "hour", "model", "request_count", "success_count", "total_cost_usd"]
    list_filter = ["date"]


@admin.register(ProviderHealth)
class ProviderHealthAdmin(admin.ModelAdmin):
    list_display = ["provider", "status", "is_healthy", "consecutive_failures", "avg_response_time_ms"]
    list_filter = ["status", "is_healthy"]
    raw_id_fields = ["provider"]
