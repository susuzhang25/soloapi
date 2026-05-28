from gateway.api.deps import _require_admin
from ninja import Router
from ninja.errors import HttpError

from apps.billing.api_common import (
    credit_package_to_dict,
    recharge_order_to_dict,
    validate_credit_package_payload,
)
from apps.billing.models import CreditPackage, CreditRechargeOrder
from apps.billing.schemas import CreditPackageIn, CreditPackageOut, RechargeOrderMarkPaidIn, RechargeOrderOut
from apps.billing.services import PackageGrantService

router = Router(tags=["Admin"])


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
            price_currency=payload.price_currency,
            credit_amount=values["credit_amount"],
            request_count=payload.request_count,
            model_scope=values["model_scope"],
            valid_days=payload.valid_days,
            is_active=payload.is_active,
            sort_order=payload.sort_order,
        )
    except ValueError as exc:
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
                package.price_currency != payload.price_currency,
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
        package.price_currency = payload.price_currency
        package.credit_amount = values["credit_amount"]
        package.request_count = payload.request_count
        package.model_scope = values["model_scope"]
        package.valid_days = payload.valid_days
        package.is_active = payload.is_active
        package.sort_order = payload.sort_order
        package.save()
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
