from django.urls import path

from gateway.views import (
    auth, dashboard, providers, users, api_keys,
    request_logs, model_pricing, settings, user_portal,
    model_mappings, system, pricing as pricing_api,
)

app_name = "gateway"

urlpatterns = [
    path("login/", auth.login_view, name="login"),
    path("logout/", auth.logout_view, name="logout"),
    path("auth/setup-status", auth.setup_status, name="setup_status"),

    path("admin/dashboard/", dashboard.dashboard, name="dashboard"),

    # Providers
    path("admin/providers/", providers.provider_list, name="provider_list"),
    path("admin/providers/tab/<str:tab>/", providers.provider_list, name="provider_list_tab"),
    path("admin/providers/create/", providers.provider_create, name="provider_create"),
    path("admin/providers/<uuid:pk>/", providers.provider_edit, name="provider_edit"),
    path("admin/providers/<uuid:pk>/toggle/", providers.provider_toggle, name="provider_toggle"),
    path("admin/providers/<uuid:pk>/delete/", providers.provider_delete, name="provider_delete"),
    path("admin/providers/<uuid:pk>/test/", providers.provider_test, name="provider_test"),
    path("admin/providers/<uuid:provider_pk>/keys/add/", providers.provider_key_add, name="provider_key_add"),
    path("admin/providers/<uuid:provider_pk>/keys/<uuid:key_pk>/delete/", providers.provider_key_delete, name="provider_key_delete"),
    path("admin/providers/<uuid:provider_pk>/keys/<uuid:key_pk>/toggle/", providers.provider_key_toggle, name="provider_key_toggle"),
    path("admin/providers/<uuid:provider_pk>/keys/<uuid:key_pk>/reveal/", providers.provider_key_reveal, name="provider_key_reveal"),
    path("admin/providers/<uuid:provider_pk>/save-as-template/", providers.template_save_from_provider, name="template_save_from_provider"),

    # Provider Templates
    path("admin/templates/", providers.template_list, name="template_list"),
    path("admin/templates/create/", providers.template_create, name="template_create"),
    path("admin/templates/<uuid:pk>/edit/", providers.template_edit, name="template_edit"),
    path("admin/templates/<uuid:pk>/delete/", providers.template_delete, name="template_delete"),

    # Model mappings
    path("admin/mappings/", model_mappings.mapping_list, name="mapping_list"),
    path("admin/mappings/create/", model_mappings.mapping_create, name="mapping_create"),
    path("admin/mappings/<int:pk>/toggle/", model_mappings.mapping_toggle, name="mapping_toggle"),
    path("admin/mappings/<int:pk>/delete/", model_mappings.mapping_delete, name="mapping_delete"),

    # Users
    path("admin/users/", users.user_list, name="user_list"),
    path("admin/users/create/", users.user_create, name="user_create"),
    path("admin/users/<uuid:pk>/", users.user_edit, name="user_edit"),
    path("admin/users/<uuid:pk>/delete/", users.user_delete, name="user_delete"),
    path("admin/users/<uuid:pk>/toggle/", users.user_toggle_status, name="user_toggle_status"),
    path("admin/users/<uuid:pk>/balance/", users.user_balance, name="user_balance"),
    path("admin/users/<uuid:pk>/transactions/", users.user_transactions, name="user_transactions"),
    path("admin/users/<uuid:pk>/reset-password/", users.user_reset_password, name="user_reset_password"),

    # API Keys (admin)
    path("admin/api-keys/", api_keys.admin_key_list, name="admin_key_list"),
    path("admin/api-keys/create/", api_keys.admin_key_create, name="admin_key_create"),
    path("admin/api-keys/<uuid:pk>/revoke/", api_keys.admin_key_revoke, name="admin_key_revoke"),
    path("admin/api-keys/<uuid:pk>/enable/", api_keys.admin_key_enable, name="admin_key_enable"),
    path("admin/api-keys/<uuid:pk>/delete/", api_keys.admin_key_delete, name="admin_key_delete"),

    # Logs
    path("admin/request-logs/", request_logs.admin_request_logs, name="admin_request_logs"),

    # Model Pricing
    path("admin/model-pricing/", model_pricing.model_pricing_list, name="model_pricing_list"),
    path("admin/model-pricing/sync/", model_pricing.model_pricing_sync, name="model_pricing_sync"),
    path("admin/model-pricing/<str:model_id>/", model_pricing.model_pricing_edit, name="model_pricing_edit"),
    path("admin/model-pricing/<str:model_id>/market-compare/", model_pricing.model_pricing_market_compare, name="model_pricing_market_compare"),
    path("admin/model-pricing/<str:model_id>/delete/", model_pricing.model_pricing_delete, name="model_pricing_delete"),

    # Settings / Backup
    path("admin/settings/", settings.backup_settings, name="backup_settings"),
    path("admin/settings/runtime/", settings.runtime_settings_update, name="runtime_settings_update"),
    path("admin/settings/backup/now/", settings.backup_now, name="backup_now"),
    path("admin/settings/backup/download/", settings.backup_download, name="backup_download"),
    path("admin/settings/backup/upload/", settings.backup_upload, name="backup_upload"),
    path("admin/settings/backup/<str:filename>/download/", settings.backup_file_download, name="backup_file_download"),
    path("admin/settings/backup/<str:filename>/delete/", settings.backup_delete, name="backup_delete"),
    path("admin/settings/backup/<str:filename>/restore/", settings.backup_restore, name="backup_restore"),

    # System JSON APIs
    path("api/admin/health/", system.health_json, name="system_health"),
    path("api/admin/stats/", system.stats_json, name="system_stats"),
    path("api/admin/reload/", system.reload_providers, name="system_reload"),
    path("api/admin/circuit-breakers/reset/", system.reset_circuit_breakers, name="system_cb_reset"),

    # User portal
    path("user/keys/", user_portal.user_keys, name="user_keys"),
    path("user/keys/<uuid:pk>/delete/", user_portal.user_key_delete, name="user_key_delete"),
    path("user/models/", user_portal.user_models, name="user_models"),
    path("user/logs/", user_portal.user_logs, name="user_logs"),
    path("user/account/", user_portal.user_account, name="user_account"),

    # Pricing API (OpenRouter integration)
    path("api/pricing/", pricing_api.pricing_list, name="pricing_list"),
    path("api/pricing/summary/", pricing_api.provider_pricing_summary, name="pricing_summary"),
    path("api/pricing/calculate/", pricing_api.pricing_calculate, name="pricing_calculate"),
    path("api/pricing/<str:model_id>/", pricing_api.pricing_detail, name="pricing_detail"),
    path("api/pricing/openrouter/preview/", pricing_api.openrouter_preview, name="openrouter_preview"),
    path("api/pricing/openrouter/sync/", pricing_api.openrouter_sync, name="openrouter_sync"),
]
