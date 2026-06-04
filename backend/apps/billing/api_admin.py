import uuid
from decimal import Decimal, InvalidOperation

from gateway.api.deps import _require_admin
from ninja import Router
from ninja.errors import HttpError

from apps.billing.api_common import (
    credit_package_to_dict,
    plan_to_dict,
    recharge_order_to_dict,
    validate_credit_package_payload,
)
from apps.billing.models import CreditPackage, CreditRechargeOrder, PaymentPriceMapping, Plan
from apps.billing.paddle import PaddleBillingService
from apps.billing.schemas import (
    CreditPackageIn,
    CreditPackageOut,
    PlanIn,
    PlanOut,
    RechargeOrderMarkPaidIn,
    RechargeOrderOut,
)
from apps.billing.services import PackageGrantService
from apps.payment.models import PaymentSettings

router = Router(tags=["Admin"])


def _validate_plan_payload(payload: PlanIn) -> dict:
    billing_interval = payload.billing_interval.strip().lower()
    if billing_interval not in {"month", "year"}:
        raise ValueError("Invalid billing_interval")
    price_currency = payload.price_currency.strip().upper() or "USD"
    if price_currency != "USD":
        raise ValueError("Subscription plans currently use USD for Paddle checkout")
    try:
        monthly_credits = Decimal(payload.monthly_credits)
        price_amount = Decimal(payload.price_amount)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Invalid decimal amount") from exc
    if monthly_credits < 0:
        raise ValueError("monthly_credits must be non-negative")
    if price_amount <= 0:
        raise ValueError("price_amount must be positive")
    return {
        "billing_interval": billing_interval,
        "monthly_credits": monthly_credits,
        "price_amount": price_amount.quantize(Decimal("0.01")),
        "price_currency": price_currency,
    }


def _sync_plan_payment_mapping(plan: Plan) -> None:
    metadata = dict(plan.metadata or {})
    price_amount = Decimal(str(metadata.get("price_amount") or "0"))
    price_currency = str(metadata.get("price_currency") or "USD").upper()
    settings = PaymentSettings.load()
    if not (settings.paddle_enabled and settings.paddle_api_key and settings.paddle_client_token):
        return
    desired_minor_amount = PaddleBillingService.amount_to_minor_units(price_amount, price_currency)
    mapping_defaults = {
        "desired_amount": desired_minor_amount,
        "desired_currency": price_currency,
        "price_amount": str(price_amount),
        "price_currency": price_currency,
    }
    mapping = (
        PaymentPriceMapping.objects.filter(
            provider="paddle",
            item_type="subscription",
            plan=plan,
            is_active=True,
        )
        .order_by("-created_at")
        .first()
    )
    if mapping:
        mapping.metadata = {**(mapping.metadata or {}), **mapping_defaults}
        mapping.workspace_product = plan.workspace_product
        mapping.credit_pack = None
        mapping.save(update_fields=["metadata", "workspace_product", "credit_pack", "updated_at"])
    else:
        mapping = PaymentPriceMapping.objects.create(
            provider="paddle",
            price_id=f"pending-plan-{plan.pk}-{uuid.uuid4().hex[:8]}",
            item_type="subscription",
            workspace_product=plan.workspace_product,
            plan=plan,
            credit_pack=None,
            is_active=True,
            metadata=mapping_defaults,
        )
    synced = PaddleBillingService.ensure_subscription_price_mapping(mapping=mapping)
    plan.metadata = {
        **metadata,
        "price_amount": str(price_amount),
        "price_currency": price_currency,
        "paddle_price_mapping_id": str(synced.pk),
    }
    plan.save(update_fields=["metadata", "updated_at"])


@router.get("/admin/plans", response=list[PlanOut])
@_require_admin
def list_plans(request, limit: int = 100, offset: int = 0):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    plans = Plan.objects.filter(workspace_product__isnull=True).order_by("sort_order", "name", "billing_interval")
    return [plan_to_dict(plan) for plan in plans[offset : offset + limit]]


@router.post("/admin/plans", response=PlanOut)
@_require_admin
def create_plan(request, payload: PlanIn):
    try:
        values = _validate_plan_payload(payload)
        metadata = {
            "price_amount": str(values["price_amount"]),
            "price_currency": values["price_currency"],
        }
        plan = Plan.objects.create(
            slug=payload.slug.strip(),
            name=payload.name.strip(),
            description=payload.description,
            plan_code=payload.slug.strip(),
            monthly_credits=values["monthly_credits"],
            billing_interval=values["billing_interval"],
            is_active=payload.is_active,
            sort_order=payload.sort_order,
            metadata=metadata,
        )
        _sync_plan_payment_mapping(plan)
    except ValueError as exc:
        if "plan" in locals():
            plan.delete()
        raise HttpError(400, str(exc)) from exc
    return plan_to_dict(Plan.objects.get(pk=plan.pk))


@router.put("/admin/plans/{plan_id}", response=PlanOut)
@_require_admin
def update_plan(request, plan_id: str, payload: PlanIn):
    plan = Plan.objects.filter(pk=plan_id, workspace_product__isnull=True).first()
    if not plan:
        raise HttpError(404, "Plan not found")
    try:
        values = _validate_plan_payload(payload)
        plan.slug = payload.slug.strip()
        plan.name = payload.name.strip()
        plan.description = payload.description
        plan.plan_code = payload.slug.strip()
        plan.monthly_credits = values["monthly_credits"]
        plan.billing_interval = values["billing_interval"]
        plan.is_active = payload.is_active
        plan.sort_order = payload.sort_order
        plan.metadata = {
            **(plan.metadata or {}),
            "price_amount": str(values["price_amount"]),
            "price_currency": values["price_currency"],
        }
        plan.save()
        _sync_plan_payment_mapping(plan)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return plan_to_dict(Plan.objects.get(pk=plan.pk))


@router.delete("/admin/plans/{plan_id}")
@_require_admin
def delete_plan(request, plan_id: str):
    plan = Plan.objects.filter(pk=plan_id, workspace_product__isnull=True).first()
    if not plan:
        raise HttpError(404, "Plan not found")
    if plan.subscriptions.exists():
        raise HttpError(400, "Plan has subscriptions and cannot be deleted; disable it instead")
    plan.delete()
    return {"detail": "Plan deleted"}


@router.get("/admin/credit-packages", response=list[CreditPackageOut])
@_require_admin
def list_credit_packages(request, limit: int = 100, offset: int = 0):
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    packages = CreditPackage.objects.all().order_by("sort_order", "price_amount", "created_at")
    return [credit_package_to_dict(package) for package in packages[offset : offset + limit]]


@router.post("/admin/credit-packages", response=CreditPackageOut)
@_require_admin
def create_credit_package(request, payload: CreditPackageIn):
    try:
        values = validate_credit_package_payload(payload)
        package = CreditPackage.objects.create(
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
        if package.payment_provider == "paddle":
            PaddleBillingService.ensure_credit_pack_price_mapping(credit_pack=package, workspace_product=None)
    except ValueError as exc:
        if "package" in locals():
            package.delete()
        raise HttpError(400, str(exc)) from exc
    return credit_package_to_dict(package)


@router.put("/admin/credit-packages/{package_id}", response=CreditPackageOut)
@_require_admin
def update_credit_package(request, package_id: str, payload: CreditPackageIn):
    package = CreditPackage.objects.filter(pk=package_id).first()
    if not package:
        raise HttpError(404, "Package not found")
    try:
        values = validate_credit_package_payload(payload)
        has_unfinished_payment_orders = CreditRechargeOrder.objects.filter(
            package=package,
            status__in=["pending", "paid"],
        ).exists()
        immutable_fields_changed = any(
            [
                package.package_type != values["package_type"],
                package.price_amount != values["price_amount"],
                package.price_currency != values["price_currency"],
                package.payment_provider != values["payment_provider"],
                package.credit_amount != values["credit_amount"],
                package.request_count != payload.request_count,
                package.model_scope != values["model_scope"],
                package.valid_days != payload.valid_days,
            ]
        )
        if has_unfinished_payment_orders and immutable_fields_changed:
            raise ValueError(
                "Package has unfinished payment orders; disable it or wait for orders to finish before changing price or benefits"
            )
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
        if package.payment_provider == "paddle":
            PaddleBillingService.ensure_credit_pack_price_mapping(credit_pack=package, workspace_product=None)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return credit_package_to_dict(package)


@router.delete("/admin/credit-packages/{package_id}")
@_require_admin
def delete_credit_package(request, package_id: str):
    package = CreditPackage.objects.filter(pk=package_id).first()
    if not package:
        raise HttpError(404, "Package not found")
    if CreditRechargeOrder.objects.filter(package=package).exists():
        raise HttpError(400, "Package has recharge orders and cannot be deleted; disable it instead")
    package.delete()
    return {"detail": "Package deleted"}


@router.get("/admin/recharge-orders", response=list[RechargeOrderOut])
@_require_admin
def list_recharge_orders(request, status: str = "", user_id: str = "", limit: int = 100):
    limit = min(limit, 500)
    PackageGrantService.expire_pending_orders(user_id=user_id or None)
    orders = CreditRechargeOrder.objects.select_related("user", "package").order_by("-created_at")
    if status:
        orders = orders.filter(status=status)
    if user_id:
        orders = orders.filter(user_id=user_id)
    return [recharge_order_to_dict(order) for order in orders[:limit]]


@router.post("/admin/recharge-orders/{order_id}/mark-paid", response=RechargeOrderOut)
@_require_admin
def mark_recharge_order_paid(request, order_id: str, payload: RechargeOrderMarkPaidIn):
    try:
        order = PackageGrantService.mark_paid(
            order_id=order_id,
            operator=request.api_user,
            payment_provider=payload.payment_provider,
            payment_trade_no=payload.payment_trade_no,
        )
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(CreditRechargeOrder.objects.select_related("user", "package").get(pk=order.pk))


@router.post("/admin/recharge-orders/{order_id}/cancel", response=RechargeOrderOut)
@_require_admin
def cancel_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, operator=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(CreditRechargeOrder.objects.select_related("user", "package").get(pk=order.pk))
