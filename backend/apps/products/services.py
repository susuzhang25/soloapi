from __future__ import annotations

import logging
import os
import re
import secrets
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings as django_settings
from django.db import transaction as db_transaction
from django.utils import timezone
from django.utils.text import slugify
from gateway.services.api_keys import api_key_digest

from apps.products.capabilities import default_capabilities_for_product_type, validate_capabilities
from apps.products.models import ModelPricing, ProductDefinition, ProductDomain, ProductUser, WorkspaceProduct
from apps.users.models import User
from apps.wallet.ledger import CreditAccountLedgerService
from apps.wallet.models import CreditAccount
from apps.workspaces.models import AccountDefaultWorkspace, Workspace, WorkspaceMember

logger = logging.getLogger(__name__)

OFFICIAL_WORKSPACE_SLUG = "soloapi-official"
TOKENROUTER_SLUG = "tokenrouter"
TOKENROUTER_CREDIT_TYPE = "tokenrouter_credit"
RESERVED_SUBDOMAIN_PREFIXES = {
    "admin",
    "api",
    "app",
    "billing",
    "cdn",
    "console",
    "login",
    "mail",
    "static",
    "support",
    "www",
}


def product_capability_config(workspace_product: WorkspaceProduct, capability_key: str) -> dict:
    settings = dict(workspace_product.capability_settings or {})
    value = settings.get(capability_key) or {}
    return dict(value) if isinstance(value, dict) else {}


def set_product_capability_config(
    workspace_product: WorkspaceProduct,
    capability_key: str,
    config: dict,
) -> WorkspaceProduct:
    settings = dict(workspace_product.capability_settings or {})
    settings[capability_key] = dict(config or {})
    workspace_product.capability_settings = settings
    workspace_product.save(update_fields=["capability_settings", "updated_at"])
    return workspace_product


def _normalized_model_ids(values) -> list[str]:
    return sorted({str(item).strip().lower() for item in values or [] if str(item).strip()})


def product_model_config(workspace_product: WorkspaceProduct) -> dict:
    config = product_capability_config(workspace_product, "ai_gateway")
    model_access_mode = str(config.get("model_access_mode") or "").strip().lower()
    if model_access_mode not in {"inherit", "explicit"}:
        model_access_mode = "explicit" if config.get("inherit_platform_models") is False else "inherit"
    step_defaults = config.get("step_defaults") if isinstance(config.get("step_defaults"), dict) else {}
    return {
        "model_access_mode": model_access_mode,
        "inherit_platform_models": bool(config.get("inherit_platform_models", True)),
        "include_virtual_models": bool(config.get("include_virtual_models", True)),
        "enabled_model_ids": _normalized_model_ids(config.get("enabled_model_ids", [])),
        "disabled_model_ids": _normalized_model_ids(config.get("disabled_model_ids", [])),
        "default_model_id": str(config.get("default_model_id") or "auto").strip().lower(),
        "user_selectable_model_ids": _normalized_model_ids(config.get("user_selectable_model_ids", [])),
        "step_defaults": {
            str(key).strip(): str(value).strip().lower()
            for key, value in step_defaults.items()
            if str(key).strip() and str(value).strip()
        },
        "user_selection_scope": str(config.get("user_selection_scope") or "final_answer_only").strip()
        or "final_answer_only",
        "user_selection_strictness": str(config.get("user_selection_strictness") or "strict").strip() or "strict",
        "allow_fallback": bool(config.get("allow_fallback", True)),
        "fallback_model_id": str(config.get("fallback_model_id") or "").strip().lower(),
        "max_credits_per_call": config.get("max_credits_per_call"),
    }


def product_enabled_model_ids(workspace_product: WorkspaceProduct) -> set[str]:
    config = product_model_config(workspace_product)
    model_ids: set[str] = set()
    if config["model_access_mode"] == "explicit":
        model_ids.update(config["enabled_model_ids"])
        return model_ids

    if config["inherit_platform_models"]:
        model_ids.update(
            model_id.lower()
            for model_id in ModelPricing.objects.filter(is_active=True).values_list("model_id", flat=True)
        )
    if config["include_virtual_models"]:
        from gateway.models import VirtualModel

        model_ids.update(
            model_id.lower()
            for model_id in VirtualModel.objects.filter(is_active=True, expose_to_users=True).values_list(
                "model_id", flat=True
            )
        )
    model_ids.update(config["enabled_model_ids"])
    model_ids.difference_update(config["disabled_model_ids"])
    return model_ids


def product_model_policy_snapshot(workspace_product: WorkspaceProduct) -> dict:
    config = product_model_config(workspace_product)
    allowed_model_ids = sorted(product_enabled_model_ids(workspace_product))
    snapshot: dict = {
        "model_access_mode": config["model_access_mode"],
        "include_virtual_models": config["include_virtual_models"],
        "allowed_model_count": len(allowed_model_ids),
    }
    if len(allowed_model_ids) <= 50:
        snapshot["allowed_model_ids"] = allowed_model_ids
    return snapshot


def product_default_model_for_purpose(
    workspace_product: WorkspaceProduct,
    *,
    purpose: str = "",
    user_requested_model: str = "",
) -> tuple[str, str]:
    config = product_model_config(workspace_product)
    purpose = (purpose or "").strip()
    user_requested_model = (user_requested_model or "").strip().lower()
    if user_requested_model and config["user_selection_scope"] == "final_answer_only" and purpose == "final_answer":
        return user_requested_model, "user"
    if user_requested_model and config["user_selection_scope"] == "all_agent_calls":
        return user_requested_model, "user"
    step_defaults = config["step_defaults"]
    if purpose and step_defaults.get(purpose):
        return step_defaults[purpose], "agent_step"
    if step_defaults.get("*"):
        return step_defaults["*"], "agent_step"
    return config["default_model_id"], "product_default"


def product_payment_config(workspace_product: WorkspaceProduct) -> dict:
    config = product_capability_config(workspace_product, "payment")
    return {
        "inherit_platform_payment": bool(config.get("inherit_platform_payment", True)),
        "enabled_payment_providers": sorted(
            {str(item).strip() for item in config.get("enabled_payment_providers", []) if str(item).strip()}
        ),
        "disabled_payment_providers": sorted(
            {str(item).strip() for item in config.get("disabled_payment_providers", []) if str(item).strip()}
        ),
    }


def product_billing_config(workspace_product: WorkspaceProduct) -> dict:
    config = product_capability_config(workspace_product, "billing")
    try:
        subscription_credit_multiplier = Decimal(str(config.get("subscription_credit_multiplier") or "1"))
    except Exception:
        subscription_credit_multiplier = Decimal("1")
    if subscription_credit_multiplier < 0:
        subscription_credit_multiplier = Decimal("0")
    return {
        "inherit_platform_plans": bool(config.get("inherit_platform_plans", True)),
        "enabled_platform_plan_codes": sorted(
            {str(item).strip() for item in config.get("enabled_platform_plan_codes", []) if str(item).strip()}
        ),
        "disabled_platform_plan_codes": sorted(
            {str(item).strip() for item in config.get("disabled_platform_plan_codes", []) if str(item).strip()}
        ),
        "subscription_credit_multiplier": str(subscription_credit_multiplier),
        "inherit_platform_packages": bool(config.get("inherit_platform_packages", True)),
        "enabled_platform_package_ids": sorted(
            {str(item).strip() for item in config.get("enabled_platform_package_ids", []) if str(item).strip()}
        ),
        "disabled_platform_package_ids": sorted(
            {str(item).strip() for item in config.get("disabled_platform_package_ids", []) if str(item).strip()}
        ),
    }


def product_subscription_credit_multiplier(workspace_product: WorkspaceProduct) -> Decimal:
    return Decimal(str(product_billing_config(workspace_product)["subscription_credit_multiplier"]))


def effective_plan_monthly_credits(plan, workspace_product: WorkspaceProduct) -> Decimal:
    amount = Decimal(str(plan.monthly_credits or "0"))
    if plan.workspace_product_id:
        return amount
    multiplier = product_subscription_credit_multiplier(workspace_product)
    return (amount * multiplier).quantize(Decimal("0.000001"))


def product_login_config(workspace_product: WorkspaceProduct) -> dict:
    settings = dict(workspace_product.settings or {})
    config = settings.get("login") if isinstance(settings.get("login"), dict) else {}
    google = config.get("google") if isinstance(config.get("google"), dict) else {}
    github = config.get("github") if isinstance(config.get("github"), dict) else {}
    return {
        "email_login_enabled": bool(config.get("email_login_enabled", True)),
        "email_registration_enabled": bool(config.get("email_registration_enabled", True)),
        "email_code_login_enabled": bool(config.get("email_code_login_enabled", True)),
        "google": {
            "enabled": bool(google.get("enabled", False)),
        },
        "github": {
            "enabled": bool(github.get("enabled", False)),
        },
    }


def set_product_login_config(workspace_product: WorkspaceProduct, config: dict) -> WorkspaceProduct:
    settings = dict(workspace_product.settings or {})
    current = settings.get("login") if isinstance(settings.get("login"), dict) else {}
    current.update(
        {
            "email_login_enabled": bool(config.get("email_login_enabled", True)),
            "email_registration_enabled": bool(config.get("email_registration_enabled", True)),
            "email_code_login_enabled": bool(config.get("email_code_login_enabled", True)),
            "google": {
                "enabled": bool((config.get("google") or {}).get("enabled", False)),
            },
            "github": {
                "enabled": bool((config.get("github") or {}).get("enabled", False)),
            },
        }
    )
    settings["login"] = current
    workspace_product.settings = settings
    workspace_product.save(update_fields=["settings", "updated_at"])
    return workspace_product


@dataclass(frozen=True)
class BootstrapResult:
    workspace: Workspace
    workspace_product: WorkspaceProduct
    product_user: ProductUser
    credit_account: CreditAccount


@dataclass(frozen=True)
class ProductDomainContext:
    kind: str
    host: str
    workspace_product: WorkspaceProduct | None = None
    product_domain: ProductDomain | None = None
    source: str = "unknown"


def product_base_domain() -> str:
    return (os.getenv("PRODUCT_BASE_DOMAIN") or "soloapi.cloud").strip().lower().rstrip(".")


def local_product_base_domain() -> str:
    return (os.getenv("LOCAL_PRODUCT_BASE_DOMAIN") or "soloapi.local").strip().lower().rstrip(".")


def normalize_domain(value: str) -> str:
    domain = (value or "").strip().lower().rstrip(".")
    domain = re.sub(r"^https?://", "", domain)
    domain = domain.split("/", 1)[0].split(":", 1)[0].strip().rstrip(".")
    if not domain or len(domain) > 255 or ".." in domain:
        raise ValueError("Invalid domain")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", domain):
        raise ValueError("Invalid domain")
    return domain


def normalize_subdomain_prefix(value: str, *, enforce_reserved: bool = True) -> str:
    prefix = (value or "").strip().lower()
    prefix = re.sub(r"[^a-z0-9-]+", "-", prefix).strip("-")
    if not prefix or len(prefix) > 63:
        raise ValueError("Invalid subdomain prefix")
    if enforce_reserved and prefix in RESERVED_SUBDOMAIN_PREFIXES:
        raise ValueError("This subdomain prefix is reserved")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", prefix):
        raise ValueError("Invalid subdomain prefix")
    return prefix


def unique_platform_subdomain(workspace_product: WorkspaceProduct, base_domain: str | None = None) -> str:
    base = normalize_domain(base_domain or product_base_domain())
    raw_slug = workspace_product.product_definition.slug or workspace_product.instance_name or "product"
    slug = normalize_subdomain_prefix(raw_slug, enforce_reserved=False)
    suffix = workspace_product.id.hex[:8]
    prefix = normalize_subdomain_prefix(f"{slug[:54]}-{suffix}", enforce_reserved=True)
    domain_name = normalize_domain(f"{prefix}.{base}")
    if not ProductDomain.objects.filter(domain=domain_name).exists():
        return domain_name
    for _ in range(5):
        prefix = normalize_subdomain_prefix(f"{slug[:54]}-{secrets.token_hex(4)}", enforce_reserved=True)
        domain_name = normalize_domain(f"{prefix}.{base}")
        if not ProductDomain.objects.filter(domain=domain_name).exists():
            return domain_name
    raise ValueError("Unable to allocate a unique platform subdomain")


def ensure_platform_product_domain(
    workspace_product: WorkspaceProduct,
    *,
    created_by: User | None = None,
) -> ProductDomain:
    base = normalize_domain(product_base_domain())
    existing = (
        ProductDomain.objects.filter(
            workspace_product=workspace_product,
            domain_type="platform_subdomain",
            domain__endswith=f".{base}",
        )
        .order_by("-is_primary", "created_at")
        .first()
    )
    if existing:
        return existing
    is_primary = not ProductDomain.objects.filter(workspace_product=workspace_product, is_primary=True).exists()
    return ProductDomain.objects.create(
        workspace_product=workspace_product,
        domain=unique_platform_subdomain(workspace_product, base),
        domain_type="platform_subdomain",
        status="active",
        verification_token=secrets.token_urlsafe(24),
        is_primary=is_primary,
        dns_provider="system",
        created_by=created_by,
        verified_at=timezone.now(),
    )


def product_commerce_enabled(workspace_product: WorkspaceProduct) -> bool:
    return bool((workspace_product.enabled_capabilities or {}).get("payment"))


def request_host(request) -> str:
    headers = getattr(request, "headers", {}) or {}
    explicit = str(headers.get("X-SoloAPI-Entry-Host") or "").strip()
    if explicit:
        return normalize_domain(explicit)
    forwarded = str(headers.get("X-Forwarded-Host") or "").split(",", 1)[0].strip()
    host = forwarded or str(headers.get("Host") or "").strip()
    return normalize_domain(host or "localhost")


def resolve_product_domain_context(request) -> ProductDomainContext:
    try:
        host = request_host(request)
    except ValueError:
        host = ""
    if not host:
        return ProductDomainContext(kind="platform", host="")

    product_domain = (
        ProductDomain.objects.select_related(
            "workspace_product",
            "workspace_product__workspace",
            "workspace_product__product_definition",
        )
        .filter(
            domain=host,
            status="active",
            workspace_product__status="active",
            workspace_product__workspace__status="active",
            workspace_product__product_definition__status="active",
        )
        .first()
    )
    if product_domain:
        return ProductDomainContext(
            kind="product",
            host=host,
            workspace_product=product_domain.workspace_product,
            product_domain=product_domain,
            source="bound_domain",
        )

    local_base = local_product_base_domain()
    if getattr(django_settings, "IS_DEVELOPMENT", False) and host.endswith(f".{local_base}"):
        slug = host[: -(len(local_base) + 1)]
        if "." not in slug and slug not in RESERVED_SUBDOMAIN_PREFIXES:
            workspace_product = (
                WorkspaceProduct.objects.select_related("workspace", "product_definition")
                .filter(
                    product_definition__slug=slug,
                    status="active",
                    workspace__status="active",
                    product_definition__status="active",
                )
                .order_by("installed_at")
                .first()
            )
            if workspace_product:
                return ProductDomainContext(
                    kind="product",
                    host=host,
                    workspace_product=workspace_product,
                    source="local_slug",
                )
    return ProductDomainContext(kind="platform", host=host)


class ProductInstallationService:
    @staticmethod
    def _default_official_owner() -> User | None:
        return (
            User.objects.filter(is_superuser=True).order_by("created_at").first()
            or User.objects.filter(role="admin").order_by("created_at").first()
            or User.objects.order_by("created_at").first()
        )

    @classmethod
    def ensure_official_workspace(cls, owner_account: User | None = None) -> Workspace:
        owner = owner_account or cls._default_official_owner()
        workspace, created = Workspace.objects.get_or_create(
            slug=OFFICIAL_WORKSPACE_SLUG,
            defaults={
                "name": "SoloAPI Official",
                "type": "official",
                "owner_account": owner,
                "status": "active",
            },
        )
        if not created and owner and workspace.owner_account_id is None:
            workspace.owner_account = owner
            workspace.save(update_fields=["owner_account", "updated_at"])
        return workspace

    @classmethod
    def ensure_tokenrouter_definition(cls, owner_account: User | None = None) -> ProductDefinition:
        official_workspace = cls.ensure_official_workspace(owner_account=owner_account)
        defaults = {
            "name": "TokenRouter",
            "description": "Official SoloAPI model gateway product.",
            "type": "router",
            "is_official": True,
            "visibility": "public",
            "status": "active",
            "installable": True,
            "auto_install_for_new_workspace": True,
            "auto_install_for_existing_workspace": True,
            "required": True,
            "allowed_workspace_types": ["personal", "developer", "team", "organization"],
            "configurable_by_workspace": False,
            "provider_mode": "platform_managed",
            "billing_mode": "product_user_wallet",
            "default_capabilities": default_capabilities_for_product_type("router"),
            "capability_schema": {},
            "default_settings": {},
            "config_schema": {},
        }
        definition, _ = ProductDefinition.objects.update_or_create(
            publisher_workspace=official_workspace,
            slug=TOKENROUTER_SLUG,
            defaults=defaults,
        )
        return definition

    @staticmethod
    def _workspace_slug_for_account(account: User) -> str:
        base = slugify(account.username or account.email or str(account.pk))[:80] or f"account-{account.pk}"
        slug = f"{base}-workspace"[:120]
        if not Workspace.objects.filter(slug=slug).exists():
            return slug
        return f"{base[:64]}-{str(account.pk)[:8]}-workspace"

    @classmethod
    def ensure_default_workspace(cls, account: User) -> Workspace:
        existing = AccountDefaultWorkspace.objects.select_related("workspace").filter(account=account).first()
        if existing:
            return existing.workspace

        workspace_type = "developer" if account.role == "admin" else "personal"
        with db_transaction.atomic():
            workspace, _ = Workspace.objects.get_or_create(
                owner_account=account,
                slug=cls._workspace_slug_for_account(account),
                defaults={
                    "name": f"{account.display_name or account.username}'s Workspace",
                    "type": workspace_type,
                    "status": "active",
                },
            )
            AccountDefaultWorkspace.objects.get_or_create(account=account, defaults={"workspace": workspace})
            WorkspaceMember.objects.update_or_create(
                workspace=workspace,
                account=account,
                defaults={
                    "role": "owner",
                    "status": "active",
                    "joined_at": timezone.now(),
                },
            )
        return workspace

    @staticmethod
    def ensure_workspace_product(
        *,
        workspace: Workspace,
        product_definition: ProductDefinition,
        installed_by_account: User | None = None,
        install_source: str = "system",
        enabled_capabilities: dict | None = None,
    ) -> WorkspaceProduct:
        capabilities = validate_capabilities(
            product_definition.type,
            enabled_capabilities or product_definition.default_capabilities,
        )
        workspace_product, created = WorkspaceProduct.objects.get_or_create(
            workspace=workspace,
            product_definition=product_definition,
            defaults={
                "instance_name": product_definition.name,
                "status": "active",
                "enabled_capabilities": capabilities,
                "capability_settings": {},
                "settings": dict(product_definition.default_settings or {}),
                "install_source": install_source,
                "installed_by_account": installed_by_account,
            },
        )
        if not created:
            changed = False
            if not workspace_product.enabled_capabilities:
                workspace_product.enabled_capabilities = capabilities
                changed = True
            if changed:
                workspace_product.save(update_fields=["enabled_capabilities", "updated_at"])
        return workspace_product

    @staticmethod
    def ensure_product_user(
        *,
        workspace_product: WorkspaceProduct,
        account: User,
        source: str = "auto",
    ) -> ProductUser:
        product_user, _ = ProductUser.objects.get_or_create(
            workspace_product=workspace_product,
            account=account,
            defaults={
                "display_name": account.display_name or account.username,
                "status": "active",
                "source": source,
            },
        )
        return product_user

    @staticmethod
    def ensure_credit_account(
        *,
        product_user: ProductUser,
        credit_type: str = TOKENROUTER_CREDIT_TYPE,
        opening_balance: Decimal | None = None,
    ) -> CreditAccount:
        credit_account, _ = CreditAccount.objects.get_or_create(
            product_user=product_user,
            credit_type=credit_type,
            defaults={
                "workspace_product": product_user.workspace_product,
                "account": product_user.account,
                "currency": "credit",
                "balance": Decimal("0"),
                "status": "active",
            },
        )
        if opening_balance is not None:
            idempotency_key = f"migration_opening_balance:{product_user.account_id}:{product_user.pk}"
            try:
                CreditAccountLedgerService.apply_credit_change(
                    credit_account_id=str(credit_account.pk),
                    amount=Decimal(opening_balance),
                    reason="migration_opening_balance",
                    source_type="user_balance_migration",
                    source_id=str(product_user.account_id),
                    idempotency_key=idempotency_key,
                    metadata={"product_user_id": str(product_user.pk)},
                )
                credit_account.refresh_from_db()
            except ValueError:
                logger.warning("Opening balance failed for product_user=%s", product_user.pk, exc_info=True)
        return credit_account

    @classmethod
    def ensure_product_signup_context(
        cls,
        *,
        workspace_product: WorkspaceProduct,
        account: User,
        source: str = "self_signup",
    ) -> BootstrapResult:
        with db_transaction.atomic():
            product_user = cls.ensure_product_user(
                workspace_product=workspace_product,
                account=account,
                source=source,
            )
            if product_user.status != "active":
                product_user.status = "active"
                product_user.save(update_fields=["status", "updated_at"])
            credit_account = cls.ensure_credit_account(product_user=product_user)
        return BootstrapResult(workspace_product.workspace, workspace_product, product_user, credit_account)

    @staticmethod
    def ensure_internal_product_user_api_key(
        *,
        workspace_product: WorkspaceProduct,
        account: User,
        source: str = "auto",
    ):
        from gateway.models import ApiKey

        with db_transaction.atomic():
            product_user = ProductInstallationService.ensure_product_user(
                workspace_product=workspace_product,
                account=account,
                source=source,
            )
            if product_user.status != "active":
                product_user.status = "active"
                product_user.save(update_fields=["status", "updated_at"])
            ProductInstallationService.ensure_credit_account(product_user=product_user)
            existing = (
                ApiKey.objects.select_for_update()
                .filter(product_user=product_user, key_type="internal_product_user", is_active=True)
                .first()
            )
            if existing:
                return existing

            raw = f"sk-internal-{secrets.token_hex(24)}"
            return ApiKey.objects.create(
                name=f"{workspace_product} internal key",
                key_hash=api_key_digest(raw),
                key_value="",
                key_prefix=raw[:20],
                user=account,
                account=account,
                created_by_account=account,
                workspace_product=workspace_product,
                product_user=product_user,
                key_type="internal_product_user",
                visibility="internal",
                scopes=["model_gateway.invoke"],
                metadata={"source": source},
            )

    @classmethod
    def existing_account_context(cls, account: User) -> BootstrapResult | None:
        product_users = ProductUser.objects.select_related(
            "workspace_product",
            "workspace_product__workspace",
            "workspace_product__product_definition",
        ).filter(
            account=account,
            status="active",
            workspace_product__status="active",
            workspace_product__workspace__status="active",
            workspace_product__product_definition__slug=TOKENROUTER_SLUG,
            workspace_product__product_definition__status="active",
        )
        product_user = product_users.filter(source="admin_grant").order_by("-joined_at").first()
        if product_user is None:
            product_user = product_users.order_by("-joined_at").first()
        if product_user is None:
            return None
        credit_account = cls.ensure_credit_account(product_user=product_user)
        return BootstrapResult(
            workspace=product_user.workspace_product.workspace,
            workspace_product=product_user.workspace_product,
            product_user=product_user,
            credit_account=credit_account,
        )

    @classmethod
    def bootstrap_account(cls, account: User, *, source: str = "auto") -> BootstrapResult:
        with db_transaction.atomic():
            workspace = cls.ensure_default_workspace(account)
            tokenrouter = cls.ensure_tokenrouter_definition(owner_account=account)
            workspace_product = cls.ensure_workspace_product(
                workspace=workspace,
                product_definition=tokenrouter,
                installed_by_account=account,
                install_source="migration" if source == "migration" else "auto",
            )
            product_user = cls.ensure_product_user(
                workspace_product=workspace_product,
                account=account,
                source="migration" if source == "migration" else "auto",
            )
            credit_account = cls.ensure_credit_account(
                product_user=product_user,
                opening_balance=account.balance,
            )
        return BootstrapResult(workspace, workspace_product, product_user, credit_account)

    @classmethod
    def backfill_existing_accounts(
        cls,
        *,
        batch_size: int = 500,
        start_id: str | None = None,
        end_id: str | None = None,
        dry_run: bool = False,
    ) -> dict:
        users = User.objects.order_by("created_at", "id")
        if start_id:
            users = users.filter(pk__gte=start_id)
        if end_id:
            users = users.filter(pk__lte=end_id)

        total = users.count()
        processed = 0
        succeeded = 0
        failed = 0
        failures: list[dict] = []
        for user in users[:batch_size]:
            processed += 1
            if dry_run:
                continue
            try:
                cls.bootstrap_account(user, source="migration")
                cls.backfill_account_product_context(user)
                succeeded += 1
            except Exception as exc:
                failed += 1
                failures.append({"account_id": str(user.pk), "error": str(exc)})
                logger.exception("Product context backfill failed for account=%s", user.pk)
        return {
            "total": total,
            "processed": processed,
            "succeeded": succeeded,
            "failed": failed,
            "dry_run": dry_run,
            "failures": failures,
        }

    @classmethod
    def backfill_account_product_context(cls, account: User) -> None:
        from gateway.models import ApiKey, RequestLog

        from apps.billing.models import CreditRechargeOrder, UserRequestQuota

        result = cls.bootstrap_account(account, source="migration")
        common = {
            "account": account,
            "product_user": result.product_user,
            "workspace_product": result.workspace_product,
        }
        ApiKey.objects.filter(user=account, account__isnull=True).update(
            **common,
            legacy_user=account,
        )
        CreditRechargeOrder.objects.filter(user=account, account__isnull=True).update(
            **common,
            credit_account=result.credit_account,
            legacy_user=account,
        )
        UserRequestQuota.objects.filter(user=account, account__isnull=True).update(**common)
        RequestLog.objects.filter(user=account, account__isnull=True).update(
            **common,
            legacy_user=account,
            owner_workspace_id_snapshot=result.workspace.id,
            product_definition_id_snapshot=result.workspace_product.product_definition_id,
        )


def product_context_for_account(account: User) -> BootstrapResult:
    return ProductInstallationService.bootstrap_account(account)
