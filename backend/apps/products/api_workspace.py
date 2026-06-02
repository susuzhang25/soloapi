import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import transaction as db_transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from gateway.api.deps import _require_auth, _ts, _user_log_to_dict
from gateway.models import ApiKey, DeploymentIntegration, RequestLog
from ninja import Body, Router
from ninja.errors import HttpError

from apps.billing.api_common import recharge_order_to_dict
from apps.billing.models import CreditRechargeOrder
from apps.products.capabilities import CAPABILITY_KEYS, validate_capabilities
from apps.products.models import ProductDefinition, ProductDeploymentBinding, ProductUser, WorkspaceProduct
from apps.products.schemas import (
    ApiKeyCreateIn,
    CapabilityUpdateIn,
    ProductCapabilitiesPatchIn,
    ProductCreateIn,
    ProductDeploymentBindingIn,
    ProductDeploymentBindingPatchIn,
    ProductPatchIn,
)
from apps.wallet.models import CreditAccount
from apps.workspaces.models import Workspace
from apps.workspaces.permissions import (
    can_create_api_key,
    can_manage_workspace,
    can_view_usage,
    get_workspace_role,
    is_platform_admin,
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
    }


def _workspace_or_404(workspace_id: str) -> Workspace:
    workspace = Workspace.objects.filter(pk=workspace_id).first()
    if not workspace:
        raise HttpError(404, "Workspace not found")
    return workspace


def _can_view_workspace(account, workspace: Workspace) -> bool:
    return is_platform_admin(account) or get_workspace_role(account, workspace) in {
        "owner",
        "admin",
        "developer",
        "viewer",
    }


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
def create_workspace_product(request, workspace_id: str, payload: ProductCreateIn = REQUIRED_BODY):
    workspace = _workspace_or_404(workspace_id)
    if not can_manage_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace admin permission required")
    if not payload.database_service_id:
        raise HttpError(400, "database_service_id is required")

    from apps.databases.models import DatabaseService

    database_service = (
        DatabaseService.objects.select_related("integration")
        .filter(
            pk=payload.database_service_id,
            workspace=workspace,
        )
        .first()
    )
    if not database_service:
        raise HttpError(400, "Database service not found")
    if database_service.status == "disabled":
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
            description=payload.description,
            type=payload.type,
            status="active",
            visibility="workspace",
            installable=False,
            default_capabilities=capabilities,
        )
        workspace_product = WorkspaceProduct.objects.create(
            workspace=workspace,
            product_definition=definition,
            installed_by_account=request.api_user,
            install_source="workspace_admin",
            instance_name=payload.name,
            status="draft",
            enabled_capabilities=capabilities,
            capability_settings={},
            settings={},
        )
    result = _workspace_product_to_dict(workspace_product)
    warnings = []
    product_database = None

    from apps.databases.services.provisioning import create_product_database

    product_database = create_product_database(
        workspace_product=workspace_product,
        service=database_service,
        account=request.api_user,
        display_name=f"{payload.name} main database",
    )
    if product_database.status == "failed":
        warnings.append(product_database.provisioning_error or "Database provisioning failed.")
    result["warnings"] = warnings
    if product_database is not None:
        result["product_database"] = _database_summary(product_database)
    return result


@router.get("/workspaces/{workspace_id}/products")
@_require_auth
def list_workspace_products(request, workspace_id: str, status: str | None = None, product_type: str | None = None):
    workspace = _workspace_or_404(workspace_id)
    if not _can_view_workspace(request.api_user, workspace):
        raise HttpError(403, "Workspace permission required")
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
    return [_product_list_item(product) for product in products]


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}")
@_require_auth
def get_workspace_product(request, workspace_id: str, workspace_product_id: str):
    workspace = _workspace_or_404(workspace_id)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    if not can_view_usage(request.api_user, workspace_product):
        raise HttpError(403, "Workspace product permission required")
    result = _product_list_item(workspace_product)
    result["resources"] = _product_resource_summary(workspace_product)
    return result


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}")
@_require_auth
def update_workspace_product(
    request, workspace_id: str, workspace_product_id: str, payload: ProductPatchIn = REQUIRED_BODY
):
    workspace = _workspace_or_404(workspace_id)
    if not can_manage_workspace(request.api_user, workspace):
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
    return get_workspace_product(request, workspace_id, workspace_product_id)


@router.patch("/workspaces/{workspace_id}/products/{workspace_product_id}/capabilities")
@_require_auth
def update_workspace_product_capabilities(
    request,
    workspace_id: str,
    workspace_product_id: str,
    payload: ProductCapabilitiesPatchIn = REQUIRED_BODY,
):
    workspace = _workspace_or_404(workspace_id)
    if not can_manage_workspace(request.api_user, workspace):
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
    return get_workspace_product(request, workspace_id, workspace_product_id)


@router.get("/workspaces/{workspace_id}/products/{workspace_product_id}/resources")
@_require_auth
def get_workspace_product_resources(request, workspace_id: str, workspace_product_id: str):
    workspace = _workspace_or_404(workspace_id)
    workspace_product = get_object_or_404(
        WorkspaceProduct.objects.select_related("workspace", "product_definition"),
        pk=workspace_product_id,
        workspace=workspace,
    )
    if not can_view_usage(request.api_user, workspace_product):
        raise HttpError(403, "Workspace product permission required")
    return _product_resource_summary(workspace_product)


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
    if not can_view_usage(request.api_user, workspace_product):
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
    if not can_manage_workspace(request.api_user, workspace):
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
    if not can_manage_workspace(request.api_user, workspace):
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
    if not can_manage_workspace(request.api_user, workspace):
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
    payload: CapabilityUpdateIn = REQUIRED_BODY,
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
