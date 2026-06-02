from __future__ import annotations

import hashlib
import secrets
from decimal import Decimal

from django.db import transaction as db_transaction
from django.db.models import Count, Q, Sum
from gateway.api.deps import _require_auth, _ts, _user_log_to_dict
from gateway.models import ApiKey, RequestLog
from ninja import Router
from ninja.errors import HttpError

from apps.billing.api_common import recharge_order_to_dict
from apps.billing.models import CreditRechargeOrder
from apps.products.capabilities import CAPABILITY_KEYS, validate_capabilities
from apps.products.models import ProductDefinition, ProductUser, WorkspaceProduct
from apps.products.schemas import ApiKeyCreateIn, CapabilityUpdateIn, ProductCreateIn
from apps.products.services import ProductInstallationService
from apps.wallet.models import CreditAccount
from apps.workspaces.models import Workspace
from apps.workspaces.permissions import can_create_api_key, can_manage_workspace, can_view_usage

router = Router(tags=["Products"])


def _workspace_product_to_dict(workspace_product: WorkspaceProduct) -> dict:
    definition = workspace_product.product_definition
    return {
        "id": str(workspace_product.id),
        "workspace_id": str(workspace_product.workspace_id),
        "product_definition_id": str(definition.id),
        "slug": definition.slug,
        "name": workspace_product.instance_name or definition.name,
        "type": definition.type,
        "status": workspace_product.status,
        "enabled_capabilities": workspace_product.enabled_capabilities or {},
        "capability_settings": workspace_product.capability_settings or {},
        "install_source": workspace_product.install_source,
        "installed_at": _ts(workspace_product.installed_at),
    }


def _database_option(payload: ProductCreateIn) -> dict:
    option = payload.database_option or {"mode": "auto"}
    mode = (option.get("mode") or "auto").strip()
    if mode not in {"auto", "select", "none"}:
        raise HttpError(400, "database_option.mode must be auto, select, or none")
    return option | {"mode": mode}


def _api_key_to_dict(key: ApiKey) -> dict:
    return {
        "id": str(key.id),
        "name": key.name or None,
        "key_prefix": key.key_prefix or None,
        "key_value": key.key_value or None,
        "is_active": key.is_active,
        "daily_limit_usd": str(key.daily_limit_usd) if key.daily_limit_usd else None,
        "workspace_product_id": str(key.workspace_product_id) if key.workspace_product_id else None,
        "product_user_id": str(key.product_user_id) if key.product_user_id else None,
        "created_at": _ts(key.created_at),
        "last_used_at": _ts(key.last_used_at),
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
def create_workspace_product(request, workspace_id: str, payload: ProductCreateIn):
    workspace = Workspace.objects.filter(pk=workspace_id).first()
    if not workspace:
        raise HttpError(404, "Workspace not found")
    if not can_manage_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    database_option = _database_option(payload)
    selected_database_service = None
    if database_option["mode"] == "select":
        from apps.databases.models import DatabaseService

        service_id = database_option.get("database_service_id")
        if not service_id:
            raise HttpError(400, "database_service_id is required when database_option.mode=select")
        selected_database_service = DatabaseService.objects.filter(pk=service_id, workspace=workspace).first()
        if not selected_database_service:
            raise HttpError(400, "Database service not found")
        if selected_database_service.status == "disabled":
            raise HttpError(400, "Database service is disabled")
    try:
        capabilities = validate_capabilities(payload.type, payload.enabled_capabilities)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc

    with db_transaction.atomic():
        definition = ProductDefinition.objects.create(
            publisher_workspace=workspace,
            slug=payload.slug,
            name=payload.name,
            type=payload.type,
            status="active",
            visibility="workspace",
            installable=False,
            default_capabilities=capabilities,
        )
        workspace_product = ProductInstallationService.ensure_workspace_product(
            workspace=workspace,
            product_definition=definition,
            installed_by_account=request.api_user,
            install_source="workspace_admin",
            enabled_capabilities=capabilities,
        )
    result = _workspace_product_to_dict(workspace_product)
    warnings = []
    product_database = None
    if database_option["mode"] != "none":
        from apps.databases.models import DatabaseService
        from apps.databases.services.provisioning import create_product_database

        service = selected_database_service
        if service is None:
            service = DatabaseService.objects.filter(
                workspace=workspace, is_default=True, status__in=["available", "pending", "error"]
            ).first()
        if service is None:
            warnings.append("No default database service configured.")
        else:
            product_database = create_product_database(
                workspace_product=workspace_product,
                service=service,
                account=request.api_user,
                name=database_option.get("name") or None,
                display_name=database_option.get("display_name") or "",
            )
            if product_database.status == "failed":
                warnings.append(product_database.provisioning_error or "Database provisioning failed.")
    result["warnings"] = warnings
    if product_database is not None:
        result["product_database"] = {
            "id": str(product_database.id),
            "name": product_database.name,
            "status": product_database.status,
            "database_service_id": str(product_database.database_service_id),
            "provisioning_error": product_database.provisioning_error,
        }
    return result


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
    if not can_view_usage(request.api_user, workspace_product):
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
    payload: CapabilityUpdateIn,
):
    workspace_product = (
        WorkspaceProduct.objects.select_related("workspace", "product_definition")
        .filter(pk=workspace_product_id)
        .first()
    )
    if not workspace_product:
        raise HttpError(404, "Workspace product not found")
    if not can_manage_workspace(request.api_user, workspace_product.workspace):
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
    return get_workspace_product_capabilities(request, workspace_product_id)


@router.get("/me/workspace-products/{workspace_product_id}/api-keys")
@_require_auth
def list_my_workspace_product_api_keys(request, workspace_product_id: str):
    _active_product_user_or_403(request.api_user, workspace_product_id)
    keys = ApiKey.objects.filter(account=request.api_user, workspace_product_id=workspace_product_id)
    return [_api_key_to_dict(key) for key in keys.order_by("-created_at")]


@router.post("/me/workspace-products/{workspace_product_id}/api-keys")
@_require_auth
def create_my_workspace_product_api_key(request, workspace_product_id: str, payload: ApiKeyCreateIn):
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
        key_hash=hashlib.sha256(raw.encode()).hexdigest(),
        key_value="",
        key_prefix=raw[:16],
        user=request.api_user,
        account=request.api_user,
        created_by_account=request.api_user,
        legacy_user=request.api_user,
        workspace_product=workspace_product,
        product_user=product_user,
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
