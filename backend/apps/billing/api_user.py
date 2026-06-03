from urllib.parse import urlencode

from gateway.api.deps import _require_auth
from ninja import Router
from ninja.errors import HttpError

from apps.billing.api_common import credit_package_to_dict, recharge_order_to_dict
from apps.billing.models import CreditPackage, CreditRechargeOrder
from apps.billing.schemas import CreditPackageOut, RechargeOrderCreateIn, RechargeOrderOut
from apps.billing.services import PackageGrantService
from apps.payment.schemas import PayOrderIn
from apps.payment.services import PaymentService
from apps.products.services import ProductInstallationService, product_billing_config, product_payment_config

router = Router(tags=["User"])


@router.get("/user/credit-packages", response=list[CreditPackageOut])
@_require_auth
def list_user_credit_packages(request):
    product_context = ProductInstallationService.bootstrap_account(request.api_user)
    config = product_billing_config(product_context.workspace_product)
    packages = CreditPackage.objects.filter(
        is_active=True,
        workspace_product=product_context.workspace_product,
    )
    if config["inherit_platform_packages"]:
        platform_packages = CreditPackage.objects.filter(is_active=True, workspace_product__isnull=True)
        disabled_ids = config["disabled_platform_package_ids"]
        if disabled_ids:
            platform_packages = platform_packages.exclude(pk__in=disabled_ids)
        enabled_ids = config["enabled_platform_package_ids"]
        if enabled_ids:
            platform_packages = platform_packages.filter(pk__in=enabled_ids)
        packages = packages | platform_packages
    packages = packages.order_by("sort_order", "price_amount", "created_at")
    return [credit_package_to_dict(package) for package in packages]


@router.get("/user/recharge-orders", response=list[RechargeOrderOut])
@_require_auth
def list_my_recharge_orders(request, limit: int = 50):
    limit = min(limit, 200)
    PackageGrantService.expire_pending_orders(user_id=str(request.api_user.pk))
    orders = (
        CreditRechargeOrder.objects.select_related("package", "user")
        .filter(user=request.api_user)
        .order_by("-created_at")[:limit]
    )
    return [recharge_order_to_dict(order) for order in orders]


@router.post("/user/recharge-orders", response=RechargeOrderOut)
@_require_auth
def create_my_recharge_order(request, payload: RechargeOrderCreateIn):
    product_context = ProductInstallationService.bootstrap_account(request.api_user)
    config = product_billing_config(product_context.workspace_product)
    package = CreditPackage.objects.filter(pk=payload.package_id, is_active=True).first()
    if not package:
        raise HttpError(404, "Package not found")
    if package.workspace_product_id and package.workspace_product_id != product_context.workspace_product.pk:
        raise HttpError(404, "Package not found")
    if not package.workspace_product_id:
        if not config["inherit_platform_packages"]:
            raise HttpError(404, "Package not found")
        if str(package.pk) in config["disabled_platform_package_ids"]:
            raise HttpError(404, "Package not found")
        enabled_ids = config["enabled_platform_package_ids"]
        if enabled_ids and str(package.pk) not in enabled_ids:
            raise HttpError(404, "Package not found")
    try:
        order = PackageGrantService.create_order(user=request.api_user, package=package)
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)


@router.post("/user/recharge-orders/{order_id}/pay")
@_require_auth
def pay_my_recharge_order(request, order_id: str, payload: PayOrderIn):
    try:
        order = CreditRechargeOrder.objects.get(pk=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    if order.status != "pending":
        raise HttpError(400, "Order is not pending")
    if order.workspace_product:
        config = product_payment_config(order.workspace_product)
        platform_methods = set(PaymentService.available_methods())
        if not config["inherit_platform_payment"] or config["enabled_payment_providers"]:
            allowed_methods = set(config["enabled_payment_providers"]) & platform_methods
        else:
            allowed_methods = set(platform_methods)
        allowed_methods.difference_update(config["disabled_payment_providers"])
        if payload.payway not in allowed_methods:
            raise HttpError(400, "Unsupported payment method")
    return_url = PaymentService.build_public_url(request, "/user/credits")
    try:
        methods = PaymentService.available_methods()
        if payload.payway not in methods:
            raise ValueError("Unsupported payment method")
        direct_checkout = payload.payway in {"lemonsqueezy", "stripe"}
        direct_checkout = direct_checkout or (payload.payway == "alipay" and PaymentService.get_alipay_provider() is not None)
        direct_checkout = direct_checkout or (
            payload.payway == "wx" and PaymentService.get_wechat_pay_provider() is not None
        )
        if direct_checkout:
            result = PaymentService.create_checkout(order=order, payway=payload.payway, return_url=return_url)
            return {"pay_url": result.pay_url, "pay_html": result.pay_html}
        token = PaymentService.ensure_checkout_token(order)
        path = "/api/mbd/checkout?" + urlencode(
            {
                "order_id": str(order.id),
                "token": token,
                "payway": payload.payway,
                "return_url": return_url,
            }
        )
        return {"pay_url": PaymentService.build_public_url(request, path), "pay_html": ""}
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc


@router.get("/user/payment/methods")
@_require_auth
def list_payment_methods(request):
    product_context = ProductInstallationService.bootstrap_account(request.api_user)
    config = product_payment_config(product_context.workspace_product)
    platform_methods = PaymentService.available_methods()
    platform_method_set = set(platform_methods)
    if not config["inherit_platform_payment"] or config["enabled_payment_providers"]:
        methods = set(config["enabled_payment_providers"]) & platform_method_set
    else:
        methods = set(platform_methods)
    methods.difference_update(config["disabled_payment_providers"])
    return {"methods": [method for method in platform_methods if method in methods]}


@router.post("/user/recharge-orders/{order_id}/cancel", response=RechargeOrderOut)
@_require_auth
def cancel_my_recharge_order(request, order_id: str):
    try:
        order = PackageGrantService.cancel_order(order_id=order_id, user=request.api_user)
    except CreditRechargeOrder.DoesNotExist:
        raise HttpError(404, "Order not found")
    except ValueError as exc:
        raise HttpError(400, str(exc)) from exc
    return recharge_order_to_dict(order)
