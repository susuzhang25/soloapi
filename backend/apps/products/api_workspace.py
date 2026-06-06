import re
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal

import httpx
from django.db import transaction as db_transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from gateway.api.deps import _append_soloapi_provider_refs, _pricing_to_dict, _require_auth, _ts, _user_log_to_dict
from gateway.models import ApiKey, DeploymentIntegration, ModelMapping, RequestLog, VirtualModel
from gateway.services.api_keys import api_key_digest
from gateway.services.deployment_integrations import upsert_managed_domain_cname_record
from ninja import Body, Router
from ninja.errors import HttpError

from apps.billing.api_common import (
    credit_package_to_dict,
    plan_to_dict,
    recharge_order_to_dict,
    validate_credit_package_payload,
)
from apps.billing.models import CreditPackage, CreditRechargeOrder, Plan
from apps.billing.paddle import PaddleBillingService
from apps.billing.schemas import CreditPackageIn
from apps.payment.models import PaymentSettings
from apps.payment.services import PaymentService
from apps.products.capabilities import CAPABILITY_KEYS, validate_capabilities
from apps.products.config_versions import (
    ProductConfigSnapshotService,
    ProductConfigVersionService,
    ProductReleaseService,
)
from apps.products.fullstack import (
    development_environment as fullstack_development_environment,
)
from apps.products.fullstack import (
    provision_fullstack_app_resources,
)
from apps.products.fullstack import (
    repository_url as fullstack_repository_url,
)
from apps.products.models import (
    ModelPricing,
    ProductConfigVersion,
    ProductDefinition,
    ProductDeploymentBinding,
    ProductDomain,
    ProductRelease,
    ProductUser,
    WorkspaceProduct,
)
from apps.products.schemas import (
    ApiKeyCreateIn,
    CapabilityUpdateIn,
    ProductBillingPatchIn,
    ProductCapabilitiesPatchIn,
    ProductConfigVersionCreateIn,
    ProductCreateIn,
    ProductDeploymentBindingIn,
    ProductDeploymentBindingPatchIn,
    ProductDomainCreateIn,
    ProductDomainPatchIn,
    ProductLoginSettingsIn,
    ProductModelsPatchIn,
    ProductPatchIn,
    ProductPaymentPatchIn,
    ProductReleaseCreateIn,
    ProductReleaseRollbackIn,
    ProductUserAddIn,
    ProductUserBalanceAdjustIn,
    ProductUserPasswordResetIn,
    ProductUserPatchIn,
)
from apps.products.services import (
    TOKENROUTER_SLUG,
    ProductInstallationService,
    ensure_platform_product_domain,
    normalize_domain,
    normalize_subdomain_prefix,
    product_base_domain,
    product_billing_config,
    product_enabled_model_ids,
    product_login_config,
    product_model_config,
    product_payment_config,
    set_product_capability_config,
    set_product_login_config,
)
from apps.users.models import User
from apps.wallet.ledger import CreditAccountLedgerService
from apps.wallet.models import CreditAccount
from apps.workspaces.models import Workspace
from apps.workspaces.permissions import (
    can_create_api_key,
    get_workspace_role,
)

router = Router(tags=["Products"])
REQUIRED_BODY = Body(...)


def _workspace_product_to_dict(workspace_product: WorkspaceProduct) -> dict:
    definition = workspace_product.product_definition
    return {
        "id": str(workspace_product.id),
        "workspace_id": str(workspace_product.workspace_id),
        "product_definition_id": str(definition.id),
        "slug": definition.slug,
        "name": workspace_product.instance_name or definition.name,
        "definition_name": definition.name,
        "description": definition.description,
        "type": definition.type,
        "status": workspace_product.status,
        "definition_status": definition.status,
        "visibility": definition.visibility,
        "enabled_capabilities": workspace_product.enabled_capabilities or {},
        "capability_settings": workspace_product.capability_settings or {},
        "settings": workspace_product.settings or {},
        "install_source": workspace_product.install_source,
        "installed_at": _ts(workspace_product.installed_at),
        "updated_at": _ts(workspace_product.updated_at),
        "builtin": bool(definition.is_official),
        "installed": True,
        "workspace_product_id": str(workspace_product.id),
    }


def _product_domain_to_dict(domain: ProductDomain) -> dict:
    return {
        "id": str(domain.id),
        "workspace_product_id": str(domain.workspace_product_id),
        "domain": domain.domain,
        "domain_type": domain.domain_type,
        "status": domain.status,
        "is_primary": domain.is_primary,
        "dns_provider": domain.dns_provider,
        "deployment_integration_id": str(domain.deployment_integration_id) if domain.deployment_integration_id else None,
        "verification_token": domain.verification_token,
        "verified_at": _ts(domain.verified_at),
        "created_at": _ts(domain.created_at),
        "updated_at": _ts(domain.updated_at),
    }


def _product_login_settings_to_dict(workspace_product: WorkspaceProduct) -> dict:
    config = product_login_config(workspace_product)
    domains = list(
        workspace_product.domains.filter(status="active").order_by("-is_primary", "domain").values_list(
            "domain", flat=True
        )
    )
    callback_domain = domains[0] if domains else f"{workspace_product.product_definition.slug}.{product_base_domain()}"
    return {
        **config,
        "callback_url": f"https://{callback_domain}/login",
        "domains": domains,
    }


def _cloudflare_zone_records(integration: DeploymentIntegration) -> list[dict]:
    token = str((integration.secret_config or {}).get("api_token") or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        return []
    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(base_url="https://api.cloudflare.com/client/v4", headers=headers, timeout=20) as client:
        response = client.get("/zones", params={"per_page": 100, "status": "active"})
        response.raise_for_status()
        payload = response.json()
    zones = payload.get("result") if isinstance(payload, dict) else []
    records = []
    for zone in zones or []:
        name = str(zone.get("name") or "").strip().lower()
        if not name:
            continue
        records.append(
            {
                "domain": name,
                "provider": "cloudflare",
                "deployment_integration_id": str(integration.id),
                "deployment_integration_name": integration.name,
                "wildcard_ready": bool((integration.metadata or {}).get("wildcard_domains", {}).get(name)),
            }
        )
    return records


def _tencent_domain_records(integration: DeploymentIntegration) -> list[dict]:
    from gateway.services.deployment_integrations import _tencent_request

    secrets_config = integration.secret_config or {}
    public = integration.public_config or {}
    secret_id = str(secrets_config.get("secret_id") or "").strip()
    secret_key = str(secrets_config.get("secret_key") or "").strip()
    if not secret_id or not secret_key:
        return []
    data = _tencent_request(
        secret_id=secret_id,
        secret_key=secret_key,
        service="dnspod",
        action="DescribeDomainList",
        version="2021-03-23",
        region=str(public.get("region") or ""),
        params={},
    )
    response = data.get("Response") if isinstance(data, dict) else {}
    domains = response.get("DomainList") if isinstance(response, dict) else []
    records = []
    for item in domains or []:
        name = str(item.get("Name") or "").strip().lower()
        if not name:
            continue
        records.append(
            {
                "domain": name,
                "provider": "tencent",
                "deployment_integration_id": str(integration.id),
                "deployment_integration_name": integration.name,
                "wildcard_ready": bool((integration.metadata or {}).get("wildcard_domains", {}).get(name)),
            }
        )
    return records


def _domain_provider_records() -> list[dict]:
    records: list[dict] = []
    integrations = DeploymentIntegration.objects.filter(provider__in=["cloudflare", "tencent"]).exclude(status="error")
    for integration in integrations:
        try:
            if integration.provider == "cloudflare":
                records.extend(_cloudflare_zone_records(integration))
            elif integration.provider == "tencent":
                records.extend(_tencent_domain_records(integration))
        except Exception as exc:
            records.append(
                {
                    "domain": "",
                    "provider": integration.provider,
                    "deployment_integration_id": str(integration.id),
                    "deployment_integration_name": integration.name,
                    "wildcard_ready": False,
                    "error": str(exc),
                }
            )
    fallback = product_base_domain()
    if fallback and not any(item.get("domain") == fallback for item in records):
        records.append(
            {
                "domain": fallback,
                "provider": "manual",
                "deployment_integration_id": None,
                "deployment_integration_name": "Manual DNS",
                "wildcard_ready": False,
            }
        )
    return records


def _sync_managed_domain_dns(
    *,
    workspace_product: WorkspaceProduct,
    deployment_integration: DeploymentIntegration | None,
    base_domain: str,
    domain_name: str,
) -> None:
    if not deployment_integration:
        return
    target_domain = normalize_domain(f"{workspace_product.product_definition.slug}.{product_base_domain()}")
    try:
        upsert_managed_domain_cname_record(
            deployment_integration,
            zone_name=base_domain,
            record_name=domain_name,
            target=target_domain,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


def _ensure_platform_product_domain_or_400(workspace_product: WorkspaceProduct, *, created_by=None) -> ProductDomain:
    try:
        return ensure_platform_product_domain(workspace_product, created_by=created_by)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


def _workspace_or_404(workspace_id: str) -> Workspace:
    workspace = Workspace.objects.filter(pk=workspace_id).first()
    if not workspace:
        raise HttpError(404, "Workspace not found")
    return workspace


def _fullstack_repository_url(workspace: Workspace, slug: str, provided_url: str = "") -> str:
    return fullstack_repository_url(workspace, slug, provided_url)


def _fullstack_development_environment(workspace: Workspace, slug: str, repository_url: str) -> dict:
    return fullstack_development_environment(workspace=workspace, slug=slug, repo_url=repository_url)


def _ensure_fullstack_development_binding(
    *,
    workspace: Workspace,
    workspace_product: WorkspaceProduct,
    created_by,
    development_environment: dict,
) -> ProductDeploymentBinding:
    integration, _ = DeploymentIntegration.objects.get_or_create(
        provider="ssh",
        name=f"{workspace.slug} development host",
        environment="dev",
        defaults={
            "status": "healthy",
            "public_config": {
                "host": development_environment["host_alias"],
                "workspace_path": development_environment["workspace_path"],
            },
            "metadata": {"managed_by": "soloapi_fullstack_app", "example": True},
            "capabilities": [
                {"key": "ssh", "label": "SSH", "status": "ready"},
                {"key": "vscode", "label": "VS Code Remote", "status": "ready"},
                {"key": "codex", "label": "Codex CLI", "status": "ready"},
            ],
        },
    )
    if integration.status != "healthy":
        integration.status = "healthy"
        integration.save(update_fields=["status", "updated_at"])
    binding, _ = ProductDeploymentBinding.objects.update_or_create(
        workspace=workspace,
        workspace_product=workspace_product,
        environment="dev",
        component_type="backend",
        name="Development Environment",
        defaults={
            "deployment_integration": integration,
            "url": development_environment["dev_url"],
            "status": "healthy",
            "notes": "Auto-created full-stack App development environment.",
            "metadata": development_environment,
            "created_by": created_by,
        },
    )
    return binding


def _can_view_workspace(account, workspace: Workspace) -> bool:
    return get_workspace_role(account, workspace) in {
        "owner",
        "admin",
        "developer",
        "viewer",
    }


def _can_manage_product_workspace(account, workspace: Workspace) -> bool:
    return get_workspace_role(account, workspace) in {"owner", "admin"}


def _usage_summary(workspace_product: WorkspaceProduct) -> dict:
    logs = RequestLog.objects.filter(
        workspace_product=workspace_product,
        created_at__gte=timezone.now() - timedelta(hours=24),
    )
    aggregates = logs.aggregate(
        requests=Count("id"),
        success=Count("id", filter=Q(status_code__gte=200, status_code__lt=400)),
        errors=Count("id", filter=Q(status_code__gte=400)),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        total_cost_usd=Sum("total_cost_usd"),
        revenue_amount_usd=Sum("revenue_amount_usd"),
        gross_profit_usd=Sum("gross_profit_usd"),
        charged_credits=Sum("charged_credits"),
    )
    return {key: str(value) if isinstance(value, Decimal) else value or 0 for key, value in aggregates.items()}


def _usage_summary_since(workspace_product: WorkspaceProduct, since) -> dict:
    logs = RequestLog.objects.filter(workspace_product=workspace_product, created_at__gte=since)
    aggregates = logs.aggregate(
        requests=Count("id"),
        success=Count("id", filter=Q(status_code__gte=200, status_code__lt=400)),
        errors=Count("id", filter=Q(status_code__gte=400)),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        total_cost_usd=Sum("total_cost_usd"),
        revenue_amount_usd=Sum("revenue_amount_usd"),
        gross_profit_usd=Sum("gross_profit_usd"),
        charged_credits=Sum("charged_credits"),
    )
    return {key: str(value) if isinstance(value, Decimal) else value or 0 for key, value in aggregates.items()}


def _database_summary(product_database) -> dict | None:
    if not product_database:
        return None
    return {
        "id": str(product_database.id),
        "database_service_id": str(product_database.database_service_id),
        "database_service_name": product_database.database_service.name if product_database.database_service else "",
        "name": product_database.name,
        "display_name": product_database.display_name,
        "external_database_id": product_database.external_database_id,
        "container_name": product_database.container_name,
        "status": product_database.status,
        "table_count": product_database.table_count,
        "connection_preview": product_database.connection_preview or {},
        "secret_preview": {
            key: f"****{str(value)[-4:]}" if value else ""
            for key, value in (product_database.secret_config or {}).items()
        },
        "provisioning_error": product_database.provisioning_error,
        "created_at": _ts(product_database.created_at),
        "updated_at": _ts(product_database.updated_at),
    }


def _deployment_binding_to_dict(binding: ProductDeploymentBinding) -> dict:
    integration = binding.deployment_integration
    return {
        "id": str(binding.id),
        "workspace_id": str(binding.workspace_id),
        "workspace_product_id": str(binding.workspace_product_id),
        "deployment_integration_id": str(binding.deployment_integration_id),
        "deployment_integration": {
            "id": str(integration.id),
            "name": integration.name,
            "provider": integration.provider,
            "status": integration.status,
        },
        "environment": binding.environment,
        "component_type": binding.component_type,
        "name": binding.name,
        "url": binding.url,
        "status": binding.status,
        "notes": binding.notes,
        "metadata": binding.metadata or {},
        "created_at": _ts(binding.created_at),
        "updated_at": _ts(binding.updated_at),
    }


def _product_resource_summary(workspace_product: WorkspaceProduct) -> dict:
    product_database = (
        workspace_product.databases.select_related("database_service")
        .exclude(status="archived")
        .order_by("-created_at")
        .first()
    )
    bindings = list(
        workspace_product.deployment_bindings.select_related("deployment_integration").order_by(
            "environment", "component_type", "name"
        )
    )
    return {
        "workspace_product_id": str(workspace_product.id),
        "database": _database_summary(product_database),
        "database_status": product_database.status if product_database else "missing",
        "deployment_bindings": [_deployment_binding_to_dict(binding) for binding in bindings],
        "deployment_binding_count": len(bindings),
    }


def _product_list_item(workspace_product: WorkspaceProduct) -> dict:
    item = _workspace_product_to_dict(workspace_product)
    product_database = (
        workspace_product.databases.select_related("database_service")
        .exclude(status="archived")
        .order_by("-created_at")
        .first()
    )
    item["database"] = _database_summary(product_database)
    item["database_status"] = product_database.status if product_database else "missing"
    item["deployment_binding_count"] = getattr(workspace_product, "deployment_binding_count", 0)
    item["usage_24h"] = _usage_summary(workspace_product)
    return item


def _builtin_product_to_dict(workspace: Workspace, definition: ProductDefinition) -> dict:
    workspace_product = (
        WorkspaceProduct.objects.select_related("workspace", "product_definition")
        .filter(workspace=workspace, product_definition=definition)
        .first()
    )
    result = {
        "slug": definition.slug,
        "name": definition.name,
        "description": definition.description,
        "type": definition.type,
        "is_official": definition.is_official,
        "installed": bool(workspace_product),
        "workspace_product_id": str(workspace_product.id) if workspace_product else None,
        "status": workspace_product.status if workspace_product else "not_installed",
        "default_capabilities": definition.default_capabilities or {},
    }
    if workspace_product:
        result["workspace_product"] = _product_list_item(workspace_product)
    return result


def _payment_inheritance_summary() -> dict:
    settings = PaymentSettings.load_with_gateway_fallback()
    providers = []
    if settings.mbd_enabled:
        providers.append("mbd")
    if settings.paddle_enabled:
        providers.append("paddle")
    if settings.stripe_enabled:
        providers.append("stripe")
    if settings.alipay_enabled:
        providers.append("alipay")
    if settings.wechat_pay_enabled:
        providers.append("wechat_pay")
    return {
        "inherited": True,
        "enabled_providers": providers,
        "email_login_enabled": settings.email_login_enabled,
        "email_registration_enabled": settings.email_registration_enabled,
        "email_code_login_enabled": settings.email_code_login_enabled,
    }


def _model_inheritance_summary() -> dict:
    from gateway.models import Provider, VirtualModel

    return {
        "inherited": True,
        "provider_count": Provider.objects.count(),
        "enabled_provider_count": Provider.objects.filter(is_enabled=True).count(),
        "model_pricing_count": ModelPricing.objects.count(),
        "active_model_count": ModelPricing.objects.filter(is_active=True).count(),
        "virtual_model_count": VirtualModel.objects.count(),
        "active_virtual_model_count": VirtualModel.objects.filter(is_active=True).count(),
    }


def _package_inheritance_summary() -> dict:
    return {
        "inherited": True,
        "package_count": CreditPackage.objects.count(),
        "active_package_count": CreditPackage.objects.filter(is_active=True).count(),
    }


def _builtin_placeholder_to_dict(workspace: Workspace, definition: ProductDefinition) -> dict:
    return {
        "id": f"builtin:{definition.slug}",
        "workspace_id": str(workspace.id),
        "product_definition_id": str(definition.id),
        "slug": definition.slug,
        "name": definition.name,
        "definition_name": definition.name,
        "description": definition.description,
        "type": definition.type,
        "status": "not_installed",
        "definition_status": definition.status,
        "visibility": definition.visibility,
        "enabled_capabilities": definition.default_capabilities or {},
        "capability_settings": {},
        "settings": definition.default_settings or {},
        "install_source": "builtin",
        "installed_at": None,
        "updated_at": _ts(definition.updated_at),
        "builtin": True,
        "installed": False,
        "workspace_product_id": None,
        "database": None,
        "database_status": "missing",
        "deployment_binding_count": 0,
        "usage_24h": {
            "requests": 0,
            "success": 0,
            "errors": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_cost_usd": "0",
            "revenue_amount_usd": "0",
            "gross_profit_usd": "0",
            "charged_credits": "0",
        },
    }


def _available_platform_payment_methods() -> list[str]:
    return PaymentService.available_methods()


def _platform_payment_provider_records() -> list[dict]:
    settings = PaymentSettings.load_with_gateway_fallback()
    available_methods = set(_available_platform_payment_methods())
    records = [
        {
            "key": "wx",
            "label": "微信支付",
            "source": "MBD Pay / 微信支付",
            "currency": "CNY",
            "system_enabled": bool(settings.mbd_enabled or settings.wechat_pay_enabled),
            "available": "wx" in available_methods,
        },
        {
            "key": "alipay",
            "label": "支付宝",
            "source": "MBD Pay / 支付宝",
            "currency": "CNY",
            "system_enabled": bool(settings.mbd_enabled or settings.alipay_enabled),
            "available": "alipay" in available_methods,
        },
        {
            "key": "paddle",
            "label": "Paddle",
            "source": "Paddle",
            "currency": "USD",
            "system_enabled": bool(settings.paddle_enabled),
            "available": bool(settings.paddle_enabled and settings.paddle_client_token),
        },
        {
            "key": "stripe",
            "label": "Stripe",
            "source": "Stripe",
            "currency": (settings.stripe_price_currency or "USD").upper(),
            "system_enabled": bool(settings.stripe_enabled),
            "available": "stripe" in available_methods,
        },
    ]
    return [record for record in records if record["system_enabled"]]


def _platform_payment_provider_keys() -> list[str]:
    return [record["key"] for record in _platform_payment_provider_records()]


def _effective_product_payment_methods(workspace_product: WorkspaceProduct) -> list[str]:
    platform_methods = _platform_payment_provider_keys()
    platform_method_set = set(platform_methods)
    config = product_payment_config(workspace_product)
    if not config["inherit_platform_payment"] or config["enabled_payment_providers"]:
        methods = set(config["enabled_payment_providers"]) & platform_method_set
    else:
        methods = set(platform_methods)
    methods.difference_update(config["disabled_payment_providers"])
    return [method for method in platform_methods if method in methods]


def _platform_payment_provider_map() -> dict[str, dict]:
    return {record["key"]: record for record in _platform_payment_provider_records()}


def _ensure_package_payment_provider(workspace_product: WorkspaceProduct, provider: str) -> str:
    provider = (provider or "").strip().lower()
    record = _platform_payment_provider_map().get(provider)
    if provider not in _effective_product_payment_methods(workspace_product):
        raise ValueError("Payment provider is not enabled for this product")
    if not record or not record.get("available"):
        raise ValueError("Payment provider is not fully configured")
    return provider


def _sync_package_payment_mapping(package: CreditPackage, workspace_product: WorkspaceProduct) -> None:
    if package.payment_provider == "paddle":
        PaddleBillingService.ensure_credit_pack_price_mapping(
            credit_pack=package,
            workspace_product=workspace_product,
        )


def _package_to_product_dict(package: CreditPackage, workspace_product: WorkspaceProduct) -> dict:
    data = credit_package_to_dict(package)
    data["source"] = "product" if package.workspace_product_id else "platform"
    data["inherited"] = not bool(package.workspace_product_id)
    if not package.workspace_product_id:
        config = product_billing_config(workspace_product)
        data["product_enabled"] = (
            config["inherit_platform_packages"] and str(package.pk) not in config["disabled_platform_package_ids"]
        )
        if config["enabled_platform_package_ids"]:
            data["product_enabled"] = (
                data["product_enabled"] and str(package.pk) in config["enabled_platform_package_ids"]
            )
    else:
        data["product_enabled"] = package.is_active
    return data


def _plan_to_product_dict(plan: Plan, workspace_product: WorkspaceProduct) -> dict:
    data = plan_to_dict(plan)
    config = product_billing_config(workspace_product)
    code = plan.plan_code or plan.slug
    data["source"] = "platform" if not plan.workspace_product_id else "product"
    data["inherited"] = not bool(plan.workspace_product_id)
    if not plan.workspace_product_id:
        data["product_enabled"] = (
            config["inherit_platform_plans"]
            and code not in config["disabled_platform_plan_codes"]
            and plan.slug not in config["disabled_platform_plan_codes"]
        )
        if config["enabled_platform_plan_codes"]:
            data["product_enabled"] = data["product_enabled"] and (
                code in config["enabled_platform_plan_codes"] or plan.slug in config["enabled_platform_plan_codes"]
            )
    else:
        data["product_enabled"] = plan.is_active
    return data


def _product_user_to_dict(product_user: ProductUser, balance_map: dict[str, Decimal]) -> dict:
    account = product_user.account
    balance = balance_map.get(str(product_user.id), Decimal("0"))
    return {
        "id": str(product_user.id),
        "account_id": str(product_user.account_id),
        "username": account.username,
        "email": account.email,
        "display_name": product_user.display_name or account.display_name or account.username,
        "account_status": account.status,
        "account_role": account.role,
        "status": product_user.status,
        "source": product_user.source,
        "balance": str(balance),
        "api_key_count": getattr(product_user, "api_key_count", 0) or 0,
        "order_count": getattr(product_user, "order_count", 0) or 0,
        "requests_30d": getattr(product_user, "requests_30d", 0) or 0,
        "charged_credits_30d": str(getattr(product_user, "charged_credits_30d", None) or Decimal("0")),
        "joined_at": _ts(product_user.joined_at),
        "last_used_at": _ts(product_user.last_used_at),
        "updated_at": _ts(product_user.updated_at),
    }


def _product_user_account_allowed(account: User) -> bool:
    return account.role == "user" and account.status == "active" and not account.is_staff and not account.is_superuser


def _unique_product_username_from_email(email: str) -> str:
    base = re.sub(r"[^A-Za-z0-9_@.+-]+", "-", email.split("@", 1)[0]).strip("-") or "product-user"
    username = base[:120]
    if not User.objects.filter(username=username).exists():
        return username
    suffix = secrets.token_hex(4)
    return f"{username[:111]}-{suffix}"


def _account_for_product_user_payload(payload: ProductUserAddIn) -> User:
    if payload.account_id:
        account = get_object_or_404(User, pk=payload.account_id)
        if not _product_user_account_allowed(account):
            raise HttpError(400, "Only active non-admin user accounts can be added as product users")
        return account

    email = (payload.email or "").strip().lower()
    if not email or "@" not in email:
        raise HttpError(400, "Product user email is required")
    account = User.objects.filter(email__iexact=email).first()
    if account:
        if not _product_user_account_allowed(account):
            raise HttpError(400, "Only active non-admin user accounts can be added as product users")
        return account
    display_name = (payload.display_name or "").strip() or email.split("@", 1)[0]
    account = User.objects.create_user(
        username=_unique_product_username_from_email(email),
        email=email,
        password=None,
        display_name=display_name,
        role="user",
        status="active",
    )
    account.set_unusable_password()
    account.save(update_fields=["password"])
    return account


def _api_key_to_dict(key: ApiKey) -> dict:
    return {
        "id": str(key.id),
        "name": key.name or None,
        "key_prefix": key.key_prefix or None,
        "key_value": key.key_value or None,
        "key_type": getattr(key, "key_type", "external_user"),
        "visibility": getattr(key, "visibility", "user_visible"),
        "is_active": key.is_active,
        "daily_limit_usd": str(key.daily_limit_usd) if key.daily_limit_usd else None,
        "workspace_product_id": str(key.workspace_product_id) if key.workspace_product_id else None,
        "product_user_id": str(key.product_user_id) if key.product_user_id else None,
        "created_at": _ts(key.created_at),
        "last_used_at": _ts(key.last_used_at),
    }


def _config_version_to_dict(config_version: ProductConfigVersion) -> dict:
    return {
        "id": str(config_version.id),
        "workspace_product_id": str(config_version.workspace_product_id),
        "version": config_version.version,
        "name": config_version.name,
        "config_json": config_version.config_json or {},
        "config_hash": config_version.config_hash,
        "change_type": config_version.change_type,
        "requires_code_patch": config_version.requires_code_patch,
        "diff_summary": config_version.diff_summary or {},
        "created_by_id": str(config_version.created_by_id) if config_version.created_by_id else None,
        "created_at": _ts(config_version.created_at),
    }


def _release_to_dict(release: ProductRelease) -> dict:
    return {
        "id": str(release.id),
        "workspace_product_id": str(release.workspace_product_id),
        "version": release.version,
        "code_ref_type": release.code_ref_type,
        "code_ref": release.code_ref,
        "config_version_id": str(release.config_version_id),
        "config_version_number": release.config_version.version if release.config_version_id else None,
        "config_snapshot": release.config_snapshot or {},
        "config_hash": release.config_hash,
        "status": release.status,
        "release_notes": release.release_notes,
        "created_by_id": str(release.created_by_id) if release.created_by_id else None,
        "created_at": _ts(release.created_at),
        "published_at": _ts(release.published_at),
    }


def _active_product_user_or_403(account, workspace_product_id: str) -> ProductUser:
    product_user = (
        ProductUser.objects.select_related(
            "workspace_product",
            "workspace_product__workspace",
            "workspace_product__product_definition",
        )
        .filter(
            account=account,
            account__role="user",
            account__status="active",
            account__is_staff=False,
            account__is_superuser=False,
            workspace_product_id=workspace_product_id,
            status="active",
            workspace_product__status="active",
            workspace_product__workspace__status="active",
            workspace_product__product_definition__status="active",
        )
        .first()
    )
    if not product_user:
        raise HttpError(403, "Product user access required")
    return product_user


@router.post("/workspaces/{workspace_id}/products")
@_require_auth
def create_workspace_product(request, workspace_id: str, payload: ProductCreateIn = REQUIRED_BODY):
    workspace = _workspace_or_404(workspace_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")

    product_mode = payload.source or "custom"
    is_gateway_product = product_mode == "gateway"
    gateway_template = None
    product_type = "router" if is_gateway_product else payload.type
    if ProductDefinition.objects.filter(publisher_workspace=workspace, slug=payload.slug).exists():
        raise HttpError(400, "Product slug already exists in this workspace")
    if is_gateway_product:
        gateway_template = ProductInstallationService.ensure_tokenrouter_definition(owner_account=request.api_user)
    try:
        capabilities = validate_capabilities(
            product_type,
            gateway_template.default_capabilities if gateway_template is not None else payload.enabled_capabilities,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    if is_gateway_product:
        capabilities["payment"] = False
    if not is_gateway_product and (payload.database_service_id or payload.database_option):
        capabilities["database"] = True
    fullstack_platform = (payload.fullstack_platform or "").strip()
    if is_gateway_product:
        product_mode = "gateway_product"
    if product_mode in {"cloudflare_fullstack", "server_fullstack"}:
        fullstack_platform = "cloudflare" if product_mode == "cloudflare_fullstack" else "server"
        product_mode = "fullstack_app"
    if product_mode == "custom":
        product_mode = "fullstack_app" if product_type == "app" else "external_service"
    if product_mode == "fullstack_app":
        fullstack_platform = "cloudflare" if fullstack_platform == "cloudflare" else "server"
    requires_database = bool(capabilities.get("database"))
    database_service = None
    if requires_database:
        from apps.databases.models import DatabaseService

        services = (
            DatabaseService.objects.select_related("integration").filter(workspace=workspace).exclude(status="disabled")
        )
        if payload.database_service_id:
            database_service = services.filter(pk=payload.database_service_id).first()
            if not database_service:
                raise HttpError(400, "Database service not found")
            if (
                product_mode == "fullstack_app"
                and fullstack_platform == "cloudflare"
                and database_service.service_type != "cloudflare_d1"
            ):
                raise HttpError(400, "Cloudflare full-stack App requires a Cloudflare D1 database service")
        else:
            if product_mode == "fullstack_app" and fullstack_platform == "cloudflare":
                d1_services = services.filter(service_type="cloudflare_d1")
                database_service = d1_services.filter(status="available").order_by("-is_default", "created_at").first()
                database_service = database_service or d1_services.order_by("-is_default", "created_at").first()
                if not database_service:
                    raise HttpError(
                        400,
                        "Cloudflare full-stack App requires a Cloudflare D1 database service",
                    )
            else:
                database_service = services.order_by("-is_default", "created_at").first()
                if not database_service:
                    raise HttpError(400, "No available database service found for this workspace")

    with db_transaction.atomic():
        settings = {
            "product_mode": product_mode,
            "external_service": payload.external_service or {},
        }
        if gateway_template is not None:
            settings["gateway_template"] = {
                "slug": TOKENROUTER_SLUG,
                "definition_id": str(gateway_template.id),
            }
        if product_mode == "fullstack_app":
            repository_url = _fullstack_repository_url(workspace, payload.slug, payload.github_repository_url)
            settings["github"] = {
                "repository_url": repository_url,
                "mode": "provided" if payload.github_repository_url else "example_generated",
                "branch": "main",
                "sync_status": "ready",
            }
            settings["development_environment"] = _fullstack_development_environment(
                workspace,
                payload.slug,
                repository_url,
            )
            settings["release_policy"] = {
                "model": "single_development_environment",
                "production_source": "latest_live_release",
            }
            settings["fullstack_platform"] = fullstack_platform
        definition = ProductDefinition.objects.create(
            publisher_workspace=workspace,
            slug=payload.slug,
            name=payload.name,
            description=payload.description,
            type=product_type,
            status="active",
            visibility="workspace",
            installable=False,
            default_capabilities=capabilities,
            capability_schema=gateway_template.capability_schema if gateway_template is not None else {},
            default_settings=gateway_template.default_settings if gateway_template is not None else {},
            config_schema=gateway_template.config_schema if gateway_template is not None else {},
            provider_mode=gateway_template.provider_mode if gateway_template is not None else "platform_managed",
            billing_mode=gateway_template.billing_mode if gateway_template is not None else "product_user_wallet",
        )
        workspace_product = WorkspaceProduct.objects.create(
            workspace=workspace,
            product_definition=definition,
            installed_by_account=request.api_user,
            install_source="workspace_admin",
            instance_name=payload.name,
            status="active" if is_gateway_product else "draft",
            enabled_capabilities=capabilities,
            capability_settings={},
            settings=settings,
        )
        _ensure_platform_product_domain_or_400(workspace_product, created_by=request.api_user)
    result = _workspace_product_to_dict(workspace_product)
    warnings = []
    product_database = None

    if database_service is not None:
        from apps.databases.services.provisioning import create_product_database

        product_database = create_product_database(
            workspace_product=workspace_product,
            service=database_service,
            account=request.api_user,
            display_name=f"{payload.name} main database",
        )
        if product_database.status == "failed":
            warnings.append(product_database.provisioning_error or "Database provisioning failed.")
    if product_mode == "fullstack_app" and (product_database is None or product_database.status != "failed"):
        provision_result = provision_fullstack_app_resources(
            workspace=workspace,
            workspace_product=workspace_product,
            product_database=product_database,
            created_by=request.api_user,
            platform=fullstack_platform,
        )
        warnings.extend(provision_result.warnings)
    result["warnings"] = warnings
    result["product_database"] = _database_summary(product_database) if product_database is not None else None
    if product_mode == "fullstack_app":
        result["resources"] = _product_resource_summary(workspace_product)
    return result


@router.get("/workspaces/{workspace_id}/builtin-products")
@_require_auth
def list_builtin_products(request, workspace_id: str):
    workspace = _workspace_or_404(workspace_id)
    if not _can_view_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace permission required")
    tokenrouter = ProductInstallationService.ensure_tokenrouter_definition(owner_account=request.api_user)
    return [_builtin_product_to_dict(workspace, tokenrouter)]


@router.post("/workspaces/{workspace_id}/builtin-products/tokenrouter/enable")
@_require_auth
def enable_tokenrouter_product(request, workspace_id: str):
    workspace = _workspace_or_404(workspace_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    definition = ProductInstallationService.ensure_tokenrouter_definition(owner_account=request.api_user)
    workspace_product = ProductInstallationService.ensure_workspace_product(
        workspace=workspace,
        product_definition=definition,
        installed_by_account=request.api_user,
        install_source="workspace_admin",
    )
    if workspace_product.status != "active":
        workspace_product.status = "active"
        workspace_product.save(update_fields=["status", "updated_at"])
    product_user = ProductInstallationService.ensure_product_user(
        workspace_product=workspace_product,
        account=request.api_user,
        source="admin_grant",
    )
    if product_user.status != "active":
        product_user.status = "active"
        product_user.save(update_fields=["status", "updated_at"])
    ProductInstallationService.ensure_credit_account(product_user=product_user)
    _ensure_platform_product_domain_or_400(workspace_product, created_by=request.api_user)
    return _builtin_product_to_dict(workspace, definition)


@router.get("/workspaces/{workspace_id}/products")
@_require_auth
def list_workspace_products(request, workspace_id: str, status: str | None = None, product_type: str | None = None):
    workspace = _workspace_or_404(workspace_id)
    if not _can_view_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace permission required")
    ProductInstallationService.ensure_tokenrouter_definition(owner_account=request.api_user)
    products = (
        WorkspaceProduct.objects.select_related("workspace", "product_definition")
        .prefetch_related("databases", "deployment_bindings")
        .filter(workspace=workspace)
        .annotate(deployment_binding_count=Count("deployment_bindings"))
        .order_by("instance_name", "installed_at")
    )
    if status:
        products = products.filter(status=status)
    if product_type:
        products = products.filter(product_definition__type=product_type)
    items = [_product_list_item(product) for product in products]
    if not status and (not product_type or product_type == "router"):
        tokenrouter = ProductDefinition.objects.filter(slug=TOKENROUTER_SLUG, is_official=True).first()
        if tokenrouter and not any(item["slug"] == TOKENROUTER_SLUG for item in items):
            items.insert(0, _builtin_placeholder_to_dict(workspace, tokenrouter))
    return items


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}")
@_require_auth
def get_workspace_product(request, workspace_id: str, workspace_product_id: str):
    workspace = _workspace_or_404(workspace_id)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    result = _product_list_item(workspace_product)
    result["resources"] = _product_resource_summary(workspace_product)
    return result


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/console")
@_require_auth
def get_workspace_product_console(request, workspace_id: str, workspace_product_id: str):
    workspace = _workspace_or_404(workspace_id)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")

    now = timezone.now()
    since_24h = now - timedelta(hours=24)
    since_7d = now - timedelta(days=7)
    since_30d = now - timedelta(days=30)
    logs_30d = RequestLog.objects.filter(workspace_product=workspace_product, created_at__gte=since_30d)
    top_models = list(
        logs_30d.values("model")
        .annotate(
            requests=Count("id"),
            charged_credits=Sum("charged_credits"),
            revenue_amount_usd=Sum("revenue_amount_usd"),
            total_cost_usd=Sum("total_cost_usd"),
        )
        .order_by("-requests")[:8]
    )
    for item in top_models:
        item["model"] = item["model"] or "unknown"
        for key in ["charged_credits", "revenue_amount_usd", "total_cost_usd"]:
            item[key] = str(item[key] or Decimal("0"))

    users = workspace_product.product_users.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(status="active")),
        disabled=Count("id", filter=Q(status="disabled")),
        suspended=Count("id", filter=Q(status="suspended")),
    )
    api_keys = ApiKey.objects.filter(workspace_product=workspace_product).aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(is_active=True)),
    )
    orders = CreditRechargeOrder.objects.filter(workspace_product=workspace_product).aggregate(
        total=Count("id"),
        paid=Count("id", filter=Q(status__in=["paid", "granted"])),
    )

    return {
        "workspace_product": _product_list_item(workspace_product),
        "is_tokenrouter": workspace_product.product_definition.slug == TOKENROUTER_SLUG,
        "usage": {
            "last_24h": _usage_summary_since(workspace_product, since_24h),
            "last_7d": _usage_summary_since(workspace_product, since_7d),
            "last_30d": _usage_summary_since(workspace_product, since_30d),
            "top_models_30d": top_models,
        },
        "users": {key: value or 0 for key, value in users.items()},
        "api_keys": {key: value or 0 for key, value in api_keys.items()},
        "orders": {key: value or 0 for key, value in orders.items()},
        "models": _model_inheritance_summary(),
        "payment": _payment_inheritance_summary(),
        "packages": _package_inheritance_summary(),
        "resources": _product_resource_summary(workspace_product),
    }


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/users")
@_require_auth
def list_workspace_product_users(
    request, workspace_id: str, workspace_product_id: str, limit: int = 100, offset: int = 0
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    since_30d = timezone.now() - timedelta(days=30)
    product_users = list(
        ProductUser.objects.select_related("account")
        .filter(
            workspace_product=workspace_product,
            account__role="user",
            account__status="active",
            account__is_staff=False,
            account__is_superuser=False,
        )
        .annotate(
            api_key_count=Count("api_keys", distinct=True),
            order_count=Count("recharge_orders", distinct=True),
            requests_30d=Count(
                "request_logs",
                filter=Q(request_logs__created_at__gte=since_30d),
                distinct=True,
            ),
            charged_credits_30d=Sum(
                "request_logs__charged_credits",
                filter=Q(request_logs__created_at__gte=since_30d),
            ),
        )
        .order_by("-joined_at")[offset : offset + limit]
    )
    balances = (
        CreditAccount.objects.filter(product_user__in=product_users, status="active")
        .values("product_user_id")
        .annotate(balance=Sum("balance"))
    )
    balance_map = {str(item["product_user_id"]): item["balance"] or Decimal("0") for item in balances}
    return [_product_user_to_dict(product_user, balance_map) for product_user in product_users]


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/users/{product_user_id}")
@_require_auth
def update_workspace_product_user(
    request,
    workspace_id: str,
    workspace_product_id: str,
    product_user_id: str,
    payload: ProductUserPatchIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    product_user = get_object_or_404(
        ProductUser.objects.select_related("account"),
        pk=product_user_id,
        workspace_product=workspace_product,
    )
    status = payload.status.strip()
    if status not in {choice[0] for choice in ProductUser.STATUS_CHOICES}:
        raise HttpError(400, "Invalid product user status")
    product_user.status = status
    product_user.save(update_fields=["status", "updated_at"])
    balance_map = {
        str(product_user.id): CreditAccount.objects.filter(product_user=product_user, status="active").aggregate(
            balance=Sum("balance")
        )["balance"]
        or Decimal("0")
    }
    return _product_user_to_dict(product_user, balance_map)


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/users/{product_user_id}/reset-password")
@_require_auth
def reset_workspace_product_user_password(
    request,
    workspace_id: str,
    workspace_product_id: str,
    product_user_id: str,
    payload: ProductUserPasswordResetIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    product_user = get_object_or_404(
        ProductUser.objects.select_related("account"),
        pk=product_user_id,
        workspace_product=workspace_product,
        account__role="user",
        account__is_staff=False,
        account__is_superuser=False,
    )
    password = (payload.new_password or "").strip()
    if len(password) < 8:
        raise HttpError(400, "Password must be at least 8 characters")
    product_user.account.set_password(password)
    product_user.account.save(update_fields=["password", "updated_at"])
    return {"detail": "Password reset"}


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/users/{product_user_id}/balance")
@_require_auth
def adjust_workspace_product_user_balance(
    request,
    workspace_id: str,
    workspace_product_id: str,
    product_user_id: str,
    payload: ProductUserBalanceAdjustIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    product_user = get_object_or_404(
        ProductUser.objects.select_related("account"),
        pk=product_user_id,
        workspace_product=workspace_product,
        account__role="user",
        account__is_staff=False,
        account__is_superuser=False,
    )
    try:
        amount = Decimal(payload.amount)
    except Exception as exc:
        raise HttpError(400, "Invalid balance amount") from exc
    if amount == 0:
        raise HttpError(400, "Balance amount cannot be zero")
    credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
    reference_id = (payload.reference_id or "").strip() or str(uuid.uuid4())
    description = (payload.description or "").strip() or f"Product user balance adjustment: {amount}"
    try:
        CreditAccountLedgerService.apply_credit_change(
            credit_account_id=str(credit_account.pk),
            amount=amount,
            reason="admin_adjustment",
            source_type="product_user_admin_adjustment",
            source_id=reference_id,
            idempotency_key=f"product_user_admin_adjustment:{workspace_product.pk}:{product_user.pk}:{reference_id}",
            metadata={
                "operator_id": str(request.api_user.pk),
                "workspace_product_id": str(workspace_product.pk),
                "description": description,
            },
            allow_negative=False,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    credit_account.refresh_from_db()
    return _product_user_to_dict(product_user, {str(product_user.id): credit_account.balance})


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/user-candidates")
@_require_auth
def list_workspace_product_user_candidates(
    request,
    workspace_id: str,
    workspace_product_id: str,
    q: str = "",
    limit: int = 100,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    limit = max(1, min(limit, 500))
    existing_account_ids = ProductUser.objects.filter(workspace_product=workspace_product).values_list(
        "account_id",
        flat=True,
    )
    users = (
        User.objects.filter(role="user", status="active", is_staff=False, is_superuser=False)
        .exclude(pk__in=existing_account_ids)
        .order_by("username")
    )
    if q:
        users = users.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(display_name__icontains=q))
    return [
        {
            "id": str(user.id),
            "username": user.username,
            "email": user.email,
            "display_name": user.display_name,
            "role": user.role,
            "status": user.status,
        }
        for user in users[:limit]
    ]


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/users")
@_require_auth
def add_workspace_product_user(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductUserAddIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    account = _account_for_product_user_payload(payload)
    product_user = ProductInstallationService.ensure_product_user(
        workspace_product=workspace_product,
        account=account,
        source="admin_grant",
    )
    if product_user.status != "active":
        product_user.status = "active"
        product_user.save(update_fields=["status", "updated_at"])
    credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
    return _product_user_to_dict(product_user, {str(product_user.id): credit_account.balance})


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/models")
@_require_auth
def list_workspace_product_models(request, workspace_id: str, workspace_product_id: str):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    config = product_model_config(workspace_product)
    enabled_model_ids = product_enabled_model_ids(workspace_product)
    pricing = list(ModelPricing.objects.filter(is_active=True).order_by("model_id"))
    mappings = ModelMapping.objects.select_related("provider").filter(is_active=True)
    provider_map: dict[str, list[dict]] = {}
    for mapping in mappings:
        provider_map.setdefault(mapping.platform_model, []).append(
            {"id": str(mapping.provider.id), "name": mapping.provider.name}
        )
    virtual_model_ids = set(
        VirtualModel.objects.filter(
            model_id__in=[mp.model_id for mp in pricing],
            is_active=True,
            expose_to_users=True,
        ).values_list("model_id", flat=True)
    )
    if config["include_virtual_models"]:
        _append_soloapi_provider_refs(provider_map, virtual_model_ids)
    models = []
    for mp in pricing:
        item = _pricing_to_dict(mp, provider_map.get(mp.model_id))
        model_key = mp.model_id.lower()
        item["product_enabled"] = model_key in enabled_model_ids
        item["explicitly_enabled"] = model_key in config["enabled_model_ids"]
        item["explicitly_disabled"] = model_key in config["disabled_model_ids"]
        item["is_virtual"] = mp.model_id in virtual_model_ids
        models.append(item)
    return {
        "config": config,
        "models": models,
    }


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/models")
@_require_auth
def update_workspace_product_models(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductModelsPatchIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    model_access_mode = payload.model_access_mode.strip().lower()
    if model_access_mode not in {"inherit", "explicit"}:
        model_access_mode = "inherit"
    config = {
        "model_access_mode": model_access_mode,
        "inherit_platform_models": payload.inherit_platform_models,
        "include_virtual_models": payload.include_virtual_models,
        "enabled_model_ids": sorted(
            {model_id.strip().lower() for model_id in payload.enabled_model_ids if model_id.strip()}
        ),
        "disabled_model_ids": sorted(
            {model_id.strip().lower() for model_id in payload.disabled_model_ids if model_id.strip()}
        ),
        "default_model_id": payload.default_model_id.strip().lower() or "auto",
        "user_selectable_model_ids": sorted(
            {model_id.strip().lower() for model_id in payload.user_selectable_model_ids if model_id.strip()}
        ),
        "step_defaults": {
            str(key).strip(): str(value).strip().lower()
            for key, value in payload.step_defaults.items()
            if str(key).strip() and str(value).strip()
        },
        "user_selection_scope": payload.user_selection_scope.strip() or "final_answer_only",
        "user_selection_strictness": payload.user_selection_strictness.strip() or "strict",
        "allow_fallback": payload.allow_fallback,
        "fallback_model_id": payload.fallback_model_id.strip().lower(),
        "max_credits_per_call": payload.max_credits_per_call,
    }
    set_product_capability_config(workspace_product, "ai_gateway", config)
    workspace_product.refresh_from_db()
    return list_workspace_product_models.__wrapped__(request, workspace_id, workspace_product_id)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/payment")
@_require_auth
def get_workspace_product_payment(request, workspace_id: str, workspace_product_id: str):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    records = _platform_payment_provider_records()
    enabled_providers = _effective_product_payment_methods(workspace_product)
    return {
        "config": product_payment_config(workspace_product),
        "available_platform_providers": [record["key"] for record in records],
        "platform_payment_providers": [
            {**record, "product_enabled": record["key"] in enabled_providers} for record in records
        ],
        "enabled_providers": enabled_providers,
    }


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/payment")
@_require_auth
def update_workspace_product_payment(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductPaymentPatchIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    platform_methods = set(_platform_payment_provider_keys())
    config = {
        "inherit_platform_payment": payload.inherit_platform_payment,
        "enabled_payment_providers": sorted(
            {provider.strip() for provider in payload.enabled_payment_providers if provider.strip()} & platform_methods
        ),
        "disabled_payment_providers": sorted(
            {provider.strip() for provider in payload.disabled_payment_providers if provider.strip()} & platform_methods
        ),
    }
    set_product_capability_config(workspace_product, "payment", config)
    workspace_product.refresh_from_db()
    return get_workspace_product_payment.__wrapped__(request, workspace_id, workspace_product_id)


@router.get("/workspaces/{workspace_id}/domain-zones")
@_require_auth
def list_workspace_domain_zones(request, workspace_id: str):
    workspace = _workspace_or_404(workspace_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    return _domain_provider_records()


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/domains")
@_require_auth
def list_workspace_product_domains(request, workspace_id: str, workspace_product_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace product permission required")
    domains = workspace_product.domains.select_related("deployment_integration").order_by("-is_primary", "domain")
    return [_product_domain_to_dict(domain) for domain in domains]


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/domains")
@_require_auth
def create_workspace_product_domain(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductDomainCreateIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    domain_type = (payload.domain_type or "platform_subdomain").strip().lower()
    if domain_type == "subdomain":
        domain_type = "platform_subdomain"
    if domain_type not in {"platform_subdomain", "managed_domain", "custom"}:
        raise HttpError(400, "Invalid domain type")
    if domain_type == "platform_subdomain":
        raise HttpError(400, "Platform subdomains are allocated automatically")
    deployment_integration = None
    dns_provider = "manual"
    if payload.deployment_integration_id:
        deployment_integration = get_object_or_404(
            DeploymentIntegration,
            pk=payload.deployment_integration_id,
            provider__in=["cloudflare", "tencent"],
        )
        dns_provider = deployment_integration.provider
    try:
        base = ""
        if domain_type == "managed_domain":
            base = normalize_domain(payload.base_domain or product_base_domain())
            if base == normalize_domain(product_base_domain()):
                raise HttpError(400, "Default platform subdomains are allocated automatically")
            prefix = normalize_subdomain_prefix(
                payload.subdomain_prefix or payload.domain.split(".", 1)[0],
                enforce_reserved=False,
            )
            domain_name = normalize_domain(f"{prefix}.{base}")
        else:
            domain_name = normalize_domain(payload.domain)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    if ProductDomain.objects.filter(domain=domain_name).exists():
        raise HttpError(400, "Domain is already bound")
    if domain_type == "managed_domain":
        _sync_managed_domain_dns(
            workspace_product=workspace_product,
            deployment_integration=deployment_integration,
            base_domain=base,
            domain_name=domain_name,
        )
    with db_transaction.atomic():
        if payload.is_primary:
            ProductDomain.objects.filter(workspace_product=workspace_product, is_primary=True).update(is_primary=False)
        domain = ProductDomain.objects.create(
            workspace_product=workspace_product,
            domain=domain_name,
            domain_type=domain_type,
            status="active" if domain_type in {"platform_subdomain", "managed_domain"} else "pending",
            verification_token=secrets.token_urlsafe(24),
            is_primary=payload.is_primary,
            dns_provider=dns_provider,
            deployment_integration=deployment_integration,
            created_by=request.api_user,
            verified_at=timezone.now() if domain_type in {"platform_subdomain", "managed_domain"} else None,
        )
    return _product_domain_to_dict(domain)


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/domains/{domain_id}")
@_require_auth
def update_workspace_product_domain(
    request,
    workspace_id: str,
    workspace_product_id: str,
    domain_id: str,
    payload: ProductDomainPatchIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    domain = get_object_or_404(ProductDomain, pk=domain_id, workspace_product=workspace_product)
    update_fields = []
    if payload.status is not None:
        status = payload.status.strip().lower()
        if status not in {choice[0] for choice in ProductDomain.STATUS_CHOICES}:
            raise HttpError(400, "Invalid domain status")
        domain.status = status
        if status in {"verified", "active"} and not domain.verified_at:
            domain.verified_at = timezone.now()
            update_fields.append("verified_at")
        update_fields.append("status")
    if payload.is_primary is not None:
        if payload.is_primary:
            ProductDomain.objects.filter(workspace_product=workspace_product, is_primary=True).exclude(
                pk=domain.pk
            ).update(is_primary=False)
        domain.is_primary = payload.is_primary
        update_fields.append("is_primary")
    if update_fields:
        update_fields.append("updated_at")
        domain.save(update_fields=sorted(set(update_fields)))
    return _product_domain_to_dict(domain)


@router.delete("/workspaces/{workspace_id}/products/{workspace_product_id}/domains/{domain_id}")
@_require_auth
def delete_workspace_product_domain(request, workspace_id: str, workspace_product_id: str, domain_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    domain = get_object_or_404(ProductDomain, pk=domain_id, workspace_product=workspace_product)
    domain.delete()
    return {"detail": "deleted"}


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/login-settings")
@_require_auth
def get_workspace_product_login_settings(request, workspace_id: str, workspace_product_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace product permission required")
    return _product_login_settings_to_dict(workspace_product)


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/login-settings")
@_require_auth
def update_workspace_product_login_settings(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductLoginSettingsIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    set_product_login_config(
        workspace_product,
        {
            "email_login_enabled": payload.email_login_enabled,
            "email_registration_enabled": payload.email_registration_enabled,
            "email_code_login_enabled": payload.email_code_login_enabled,
            "google": payload.google.dict(),
            "github": payload.github.dict(),
        },
    )
    workspace_product.refresh_from_db()
    return _product_login_settings_to_dict(workspace_product)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/packages")
@_require_auth
def list_workspace_product_packages(request, workspace_id: str, workspace_product_id: str):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    config = product_billing_config(workspace_product)
    packages = list(
        CreditPackage.objects.filter(workspace_product=workspace_product).order_by(
            "sort_order",
            "price_amount",
            "created_at",
        )
    )
    platform_packages = []
    if config["inherit_platform_packages"]:
        platform_queryset = CreditPackage.objects.filter(workspace_product__isnull=True).order_by(
            "sort_order",
            "price_amount",
            "created_at",
        )
        platform_packages = list(platform_queryset)
    platform_plans = list(
        Plan.objects.filter(is_active=True, workspace_product__isnull=True).order_by(
            "sort_order",
            "name",
            "billing_interval",
            "created_at",
        )
    )
    return {
        "config": config,
        "plans": [_plan_to_product_dict(plan, workspace_product) for plan in platform_plans],
        "packages": [_package_to_product_dict(package, workspace_product) for package in platform_packages + packages],
    }


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/packages/settings")
@_require_auth
def update_workspace_product_package_settings(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductBillingPatchIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    try:
        subscription_credit_multiplier = Decimal(str(payload.subscription_credit_multiplier or "1"))
    except Exception as exc:
        raise HttpError(400, "Invalid subscription credit multiplier") from exc
    if subscription_credit_multiplier < 0:
        raise HttpError(400, "subscription credit multiplier must be non-negative")
    config = {
        "inherit_platform_plans": payload.inherit_platform_plans,
        "enabled_platform_plan_codes": sorted(
            {plan_code.strip() for plan_code in payload.enabled_platform_plan_codes if plan_code.strip()}
        ),
        "disabled_platform_plan_codes": sorted(
            {plan_code.strip() for plan_code in payload.disabled_platform_plan_codes if plan_code.strip()}
        ),
        "subscription_credit_multiplier": str(subscription_credit_multiplier),
        "inherit_platform_packages": payload.inherit_platform_packages,
        "enabled_platform_package_ids": sorted(
            {package_id.strip() for package_id in payload.enabled_platform_package_ids if package_id.strip()}
        ),
        "disabled_platform_package_ids": sorted(
            {package_id.strip() for package_id in payload.disabled_platform_package_ids if package_id.strip()}
        ),
    }
    set_product_capability_config(workspace_product, "billing", config)
    workspace_product.refresh_from_db()
    return list_workspace_product_packages.__wrapped__(request, workspace_id, workspace_product_id)


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/packages")
@_require_auth
def create_workspace_product_package(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: CreditPackageIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    try:
        values = validate_credit_package_payload(payload)
        _ensure_package_payment_provider(workspace_product, values["payment_provider"])
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    package = CreditPackage.objects.create(
        workspace_product=workspace_product,
        name=payload.name,
        description=payload.description,
        package_type=values["package_type"],
        price_amount=values["price_amount"],
        price_currency=values["price_currency"],
        payment_provider=values["payment_provider"],
        credit_amount=values["credit_amount"],
        request_count=payload.request_count,
        model_scope=values["model_scope"],
        valid_days=payload.valid_days,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    try:
        _sync_package_payment_mapping(package, workspace_product)
    except ValueError as exc:
        package.delete()
        raise HttpError(400, str(exc)) from exc
    return _package_to_product_dict(package, workspace_product)


@router.put("/workspaces/{workspace_id}/products/{workspace_product_id}/packages/{package_id}")
@_require_auth
def update_workspace_product_package(
    request,
    workspace_id: str,
    workspace_product_id: str,
    package_id: str,
    payload: CreditPackageIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    package = get_object_or_404(CreditPackage, pk=package_id, workspace_product=workspace_product)
    try:
        values = validate_credit_package_payload(payload)
        _ensure_package_payment_provider(workspace_product, values["payment_provider"])
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    package.name = payload.name
    package.description = payload.description
    package.package_type = values["package_type"]
    package.price_amount = values["price_amount"]
    package.price_currency = values["price_currency"]
    package.payment_provider = values["payment_provider"]
    package.credit_amount = values["credit_amount"]
    package.request_count = payload.request_count
    package.model_scope = values["model_scope"]
    package.valid_days = payload.valid_days
    package.is_active = payload.is_active
    package.sort_order = payload.sort_order
    package.save()
    try:
        _sync_package_payment_mapping(package, workspace_product)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _package_to_product_dict(package, workspace_product)


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}")
@_require_auth
def update_workspace_product(
    request, workspace_id: str, workspace_product_id: str, payload: ProductPatchIn = REQUIRED_BODY
):
    workspace = _workspace_or_404(workspace_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    definition = workspace_product.product_definition
    definition_fields = []
    product_fields = []
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HttpError(400, "Product name is required")
        definition.name = name
        workspace_product.instance_name = name
        definition_fields.append("name")
        product_fields.append("instance_name")
    if payload.slug is not None:
        slug = payload.slug.strip()
        if not slug:
            raise HttpError(400, "Product slug is required")
        if (
            ProductDefinition.objects.filter(publisher_workspace=workspace, slug=slug)
            .exclude(pk=definition.pk)
            .exists()
        ):
            raise HttpError(400, "Product slug already exists in this workspace")
        definition.slug = slug
        definition_fields.append("slug")
    if payload.description is not None:
        definition.description = payload.description
        definition_fields.append("description")
    if payload.type is not None:
        try:
            capabilities = validate_capabilities(payload.type, workspace_product.enabled_capabilities)
        except ValueError as exc:
            raise HttpError(400, str(exc)) from exc
        definition.type = payload.type
        workspace_product.enabled_capabilities = capabilities
        definition.default_capabilities = capabilities
        definition_fields.extend(["type", "default_capabilities"])
        product_fields.append("enabled_capabilities")
    if payload.status is not None:
        if payload.status not in {choice[0] for choice in WorkspaceProduct.STATUS_CHOICES}:
            raise HttpError(400, "Invalid product status")
        workspace_product.status = payload.status
        product_fields.append("status")
    if definition_fields:
        definition_fields.append("updated_at")
        definition.save(update_fields=sorted(set(definition_fields)))
    if product_fields:
        product_fields.append("updated_at")
        workspace_product.save(update_fields=sorted(set(product_fields)))
    return get_workspace_product.__wrapped__(request, workspace_id, workspace_product_id)


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/capabilities")
@_require_auth
def update_workspace_product_capabilities(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductCapabilitiesPatchIn = REQUIRED_BODY,
):
    workspace = _workspace_or_404(workspace_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    try:
        capabilities = validate_capabilities(workspace_product.product_definition.type, payload.enabled_capabilities)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    workspace_product.enabled_capabilities = capabilities
    workspace_product.save(update_fields=["enabled_capabilities", "updated_at"])
    definition = workspace_product.product_definition
    definition.default_capabilities = capabilities
    definition.save(update_fields=["default_capabilities", "updated_at"])
    return get_workspace_product.__wrapped__(request, workspace_id, workspace_product_id)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/resources")
@_require_auth
def get_workspace_product_resources(request, workspace_id: str, workspace_product_id: str):
    workspace = _workspace_or_404(workspace_id)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    return _product_resource_summary(workspace_product)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/config/current")
@_require_auth
def get_workspace_product_current_config(request, workspace_id: str, workspace_product_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    snapshot = ProductConfigSnapshotService.build(workspace_product)
    return {
        "workspace_product_id": str(workspace_product.id),
        "draft_config_version_id": str(workspace_product.draft_config_version_id)
        if workspace_product.draft_config_version_id
        else None,
        "testing_release_id": str(workspace_product.testing_release_id)
        if workspace_product.testing_release_id
        else None,
        "live_release_id": str(workspace_product.live_release_id) if workspace_product.live_release_id else None,
        "current_draft_snapshot": snapshot,
    }


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/config/versions")
@_require_auth
def create_workspace_product_config_version(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductConfigVersionCreateIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    config_version = ProductConfigVersionService.create_from_current(
        workspace_product=workspace_product,
        created_by=request.api_user,
        name=payload.name,
    )
    return _config_version_to_dict(config_version)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/config/versions")
@_require_auth
def list_workspace_product_config_versions(request, workspace_id: str, workspace_product_id: str):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    versions = workspace_product.config_versions.select_related("created_by").order_by("-version")
    return [_config_version_to_dict(config_version) for config_version in versions]


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/config/versions/{config_version_id}")
@_require_auth
def get_workspace_product_config_version(
    request,
    workspace_id: str,
    workspace_product_id: str,
    config_version_id: str,
):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    config_version = get_object_or_404(
        ProductConfigVersion.objects.select_related("created_by"),
        pk=config_version_id,
        workspace_product=workspace_product,
    )
    return _config_version_to_dict(config_version)


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/releases")
@_require_auth
def create_workspace_product_release(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductReleaseCreateIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    config_version = get_object_or_404(
        ProductConfigVersion,
        pk=payload.config_version_id,
        workspace_product=workspace_product,
    )
    try:
        release = ProductReleaseService.create_release(
            workspace_product=workspace_product,
            config_version=config_version,
            version=payload.version,
            code_ref_type=payload.code_ref_type,
            code_ref=payload.code_ref,
            release_notes=payload.release_notes,
            created_by=request.api_user,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _release_to_dict(release)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/releases")
@_require_auth
def list_workspace_product_releases(request, workspace_id: str, workspace_product_id: str):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    releases = workspace_product.releases.select_related("config_version", "created_by").order_by(
        "-published_at", "-created_at"
    )
    return [_release_to_dict(release) for release in releases]


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/releases/{release_id}/publish-testing")
@_require_auth
def publish_workspace_product_release_testing(request, workspace_id: str, workspace_product_id: str, release_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    release = get_object_or_404(ProductRelease, pk=release_id, workspace_product=workspace_product)
    try:
        release = ProductReleaseService.publish_testing(release)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _release_to_dict(release)


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/releases/{release_id}/publish-live")
@_require_auth
def publish_workspace_product_release_live(request, workspace_id: str, workspace_product_id: str, release_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    release = get_object_or_404(ProductRelease, pk=release_id, workspace_product=workspace_product)
    try:
        release = ProductReleaseService.publish_live(release)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _release_to_dict(release)


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/releases/{release_id}/rollback")
@_require_auth
def rollback_workspace_product_release(
    request,
    workspace_id: str,
    workspace_product_id: str,
    release_id: str,
    payload: ProductReleaseRollbackIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    current_release = get_object_or_404(ProductRelease, pk=release_id, workspace_product=workspace_product)
    target_release = get_object_or_404(
        ProductRelease, pk=payload.target_release_id, workspace_product=workspace_product
    )
    try:
        release = ProductReleaseService.rollback_live(current_release=current_release, target_release=target_release)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return _release_to_dict(release)


def _workspace_product_for_resource(workspace_id: str, workspace_product_id: str) -> tuple[Workspace, WorkspaceProduct]:
    workspace = _workspace_or_404(workspace_id)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    return workspace, workspace_product


def _validate_deployment_binding_values(
    *,
    environment: str | None = None,
    component_type: str | None = None,
    status: str | None = None,
) -> None:
    if environment is not None and environment not in {
        choice[0] for choice in ProductDeploymentBinding.ENVIRONMENT_CHOICES
    }:
        raise HttpError(400, "Invalid deployment environment")
    if component_type is not None and component_type not in {
        choice[0] for choice in ProductDeploymentBinding.COMPONENT_TYPE_CHOICES
    }:
        raise HttpError(400, "Invalid deployment component_type")
    if status is not None and status not in {choice[0] for choice in ProductDeploymentBinding.STATUS_CHOICES}:
        raise HttpError(400, "Invalid deployment status")


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/deployment-bindings")
@_require_auth
def list_product_deployment_bindings(request, workspace_id: str, workspace_product_id: str):
    _, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    return [
        _deployment_binding_to_dict(binding)
        for binding in workspace_product.deployment_bindings.select_related("deployment_integration").all()
    ]


@router.post("/workspaces/{workspace_id}/products/{workspace_product_id}/deployment-bindings")
@_require_auth
def create_product_deployment_binding(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductDeploymentBindingIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    _validate_deployment_binding_values(
        environment=payload.environment,
        component_type=payload.component_type,
        status=payload.status,
    )
    integration = get_object_or_404(DeploymentIntegration, pk=payload.deployment_integration_id)
    binding = ProductDeploymentBinding.objects.create(
        workspace=workspace,
        workspace_product=workspace_product,
        deployment_integration=integration,
        environment=payload.environment,
        component_type=payload.component_type,
        name=payload.name.strip() or integration.name or payload.component_type,
        url=payload.url.strip(),
        status=payload.status,
        notes=payload.notes,
        metadata=payload.metadata or {},
        created_by=request.api_user,
    )
    return _deployment_binding_to_dict(binding)


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/deployment-bindings/{binding_id}")
@_require_auth
def update_product_deployment_binding(
    request,
    workspace_id: str,
    workspace_product_id: str,
    binding_id: str,
    payload: ProductDeploymentBindingPatchIn = REQUIRED_BODY,
):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    binding = get_object_or_404(
        ProductDeploymentBinding.objects.select_related("deployment_integration"),
        pk=binding_id,
        workspace=workspace,
        workspace_product=workspace_product,
    )
    _validate_deployment_binding_values(
        environment=payload.environment,
        component_type=payload.component_type,
        status=payload.status,
    )
    fields = []
    if payload.deployment_integration_id is not None:
        binding.deployment_integration = get_object_or_404(DeploymentIntegration, pk=payload.deployment_integration_id)
        fields.append("deployment_integration")
    for field in ["environment", "component_type", "name", "url", "status", "notes", "metadata"]:
        value = getattr(payload, field)
        if value is not None:
            setattr(binding, field, value.strip() if isinstance(value, str) else value)
            fields.append(field)
    if fields:
        fields.append("updated_at")
        binding.save(update_fields=sorted(set(fields)))
    return _deployment_binding_to_dict(binding)


@router.delete("/workspaces/{workspace_id}/products/{workspace_product_id}/deployment-bindings/{binding_id}")
@_require_auth
def delete_product_deployment_binding(request, workspace_id: str, workspace_product_id: str, binding_id: str):
    workspace, workspace_product = _workspace_product_for_resource(workspace_id, workspace_product_id)
    if not _can_manage_product_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    binding = get_object_or_404(
        ProductDeploymentBinding,
        pk=binding_id,
        workspace=workspace,
        workspace_product=workspace_product,
    )
    binding.delete()
    return {"deleted": True}


@router.get("/workspace-products/{workspace_product_id}/capabilities")
@_require_auth
def get_workspace_product_capabilities(request, workspace_product_id: str):
    workspace_product = (
        WorkspaceProduct.objects.select_related("workspace", "product_definition")
        .filter(pk=workspace_product_id)
        .first()
    )
    if not workspace_product:
        raise HttpError(404, "Workspace product not found")
    if not _can_view_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace product permission required")
    return {
        "workspace_product_id": str(workspace_product.id),
        "product_type": workspace_product.product_definition.type,
        "enabled_capabilities": workspace_product.enabled_capabilities or {},
        "capability_settings": workspace_product.capability_settings or {},
    }


@router.patch("/workspace-products/{workspace_product_id}/capabilities/{capability_key}")
@_require_auth
def update_workspace_product_capability(
    request,
    workspace_product_id: str,
    capability_key: str,
    payload: CapabilityUpdateIn = REQUIRED_BODY,
):
    workspace_product = (
        WorkspaceProduct.objects.select_related("workspace", "product_definition")
        .filter(pk=workspace_product_id)
        .first()
    )
    if not workspace_product:
        raise HttpError(404, "Workspace product not found")
    if not _can_manage_product_workspace(request.api_user, workspace_product.workspace):
        raise HttpError(403, "Workspace admin permission required")
    if capability_key not in CAPABILITY_KEYS:
        raise HttpError(400, "Unknown product capability")

    enabled = dict(workspace_product.enabled_capabilities or {})
    enabled[capability_key] = payload.enabled
    try:
        workspace_product.enabled_capabilities = validate_capabilities(
            workspace_product.product_definition.type,
            enabled,
        )
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc

    settings = dict(workspace_product.capability_settings or {})
    if payload.config:
        settings[capability_key] = payload.config
    workspace_product.capability_settings = settings
    workspace_product.save(update_fields=["enabled_capabilities", "capability_settings", "updated_at"])
    return get_workspace_product_capabilities.__wrapped__(request, workspace_product_id)


@router.get("/me/workspace-products/{workspace_product_id}/api-keys")
@_require_auth
def list_my_workspace_product_api_keys(request, workspace_product_id: str):
    _active_product_user_or_403(request.api_user, workspace_product_id)
    keys = ApiKey.objects.filter(
        account=request.api_user,
        workspace_product_id=workspace_product_id,
        visibility="user_visible",
    )
    return [_api_key_to_dict(key) for key in keys.order_by("-created_at")]


@router.post("/me/workspace-products/{workspace_product_id}/api-keys")
@_require_auth
def create_my_workspace_product_api_key(request, workspace_product_id: str, payload: ApiKeyCreateIn = REQUIRED_BODY):
    product_user = _active_product_user_or_403(request.api_user, workspace_product_id)
    workspace_product = product_user.workspace_product
    if not can_create_api_key(request.api_user, workspace_product):
        raise HttpError(403, "API key permission required")

    dl = None
    if payload.daily_limit_usd:
        try:
            dl = Decimal(payload.daily_limit_usd)
        except Exception:
            raise HttpError(400, "Invalid daily_limit_usd") from None

    raw = f"sk-solo-{secrets.token_hex(24)}"
    key = ApiKey.objects.create(
        name=payload.name,
        key_hash=api_key_digest(raw),
        key_value=raw,
        key_prefix=raw[:16],
        user=request.api_user,
        account=request.api_user,
        created_by_account=request.api_user,
        legacy_user=request.api_user,
        workspace_product=workspace_product,
        product_user=product_user,
        key_type="external_user",
        visibility="user_visible",
        daily_limit_usd=dl,
    )
    data = _api_key_to_dict(key)
    data["raw_key"] = raw
    return data


@router.get("/me/workspace-products/{workspace_product_id}/wallet")
@_require_auth
def get_my_workspace_product_wallet(request, workspace_product_id: str):
    product_user = _active_product_user_or_403(request.api_user, workspace_product_id)
    wallet = CreditAccount.objects.filter(
        account=request.api_user,
        workspace_product_id=workspace_product_id,
        product_user=product_user,
        status="active",
    ).first()
    if not wallet:
        raise HttpError(404, "Wallet not found")
    return {
        "id": str(wallet.id),
        "workspace_product_id": str(wallet.workspace_product_id),
        "product_user_id": str(wallet.product_user_id),
        "credit_type": wallet.credit_type,
        "currency": wallet.currency,
        "balance": str(wallet.balance),
        "version": wallet.version,
    }


@router.get("/me/workspace-products/{workspace_product_id}/orders")
@_require_auth
def list_my_workspace_product_orders(request, workspace_product_id: str, limit: int = 50):
    product_user = _active_product_user_or_403(request.api_user, workspace_product_id)
    orders = CreditRechargeOrder.objects.select_related("package", "user").filter(
        account=request.api_user,
        workspace_product_id=workspace_product_id,
        product_user=product_user,
    )
    return [recharge_order_to_dict(order) for order in orders.order_by("-created_at")[: min(limit, 200)]]


@router.get("/me/workspace-products/{workspace_product_id}/usage")
@_require_auth
def get_my_workspace_product_usage(request, workspace_product_id: str):
    product_user = _active_product_user_or_403(request.api_user, workspace_product_id)
    logs = RequestLog.objects.filter(
        account=request.api_user,
        workspace_product_id=workspace_product_id,
        product_user=product_user,
    )
    aggregates = logs.aggregate(
        requests=Count("id"),
        success=Count("id", filter=Q(status_code__gte=200, status_code__lt=400)),
        errors=Count("id", filter=Q(status_code__gte=400)),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        charged_credits=Sum("charged_credits"),
    )
    return {
        "summary": {key: aggregates[key] or 0 for key in aggregates},
        "recent_logs": [_user_log_to_dict(log) for log in logs.order_by("-created_at")[:20]],
    }
