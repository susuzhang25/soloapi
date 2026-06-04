from __future__ import annotations

import uuid

from django.conf import settings
from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.utils import timezone
from gateway.services.quota import normalize_model_scope

from apps.billing.models import CreditPackage, CreditRechargeOrder, Plan, UserRequestQuota
from apps.products.models import WorkspaceProduct
from apps.products.services import ProductInstallationService
from apps.users.models import User
from apps.wallet.ledger import CreditAccountLedgerService
from apps.wallet.models import Transaction


class PackageGrantService:
    ORDER_EXPIRE_MINUTES = getattr(settings, "CREDIT_ORDER_EXPIRE_MINUTES", 30)
    MAX_PENDING_ORDERS_PER_USER = getattr(settings, "CREDIT_MAX_PENDING_ORDERS_PER_USER", 5)
    ORDER_NO_CREATE_RETRIES = 5
    ORDER_PREFIX = getattr(settings, "CREDIT_ORDER_PREFIX", "CR")

    @classmethod
    def generate_order_no(cls) -> str:
        prefix = "".join(ch for ch in cls.ORDER_PREFIX.upper() if ch.isalnum())[:6] or "CR"
        timestamp = f"{timezone.now():%y%m%d%H%M%S}"
        suffix_len = max(8, 32 - len(prefix) - len(timestamp))
        return f"{prefix}{timestamp}{uuid.uuid4().hex[:suffix_len].upper()}"

    @staticmethod
    def expire_pending_orders(*, user_id: str | None = None) -> int:
        orders = CreditRechargeOrder.objects.filter(
            status="pending",
            expires_at__isnull=False,
            expires_at__lte=timezone.now(),
        )
        if user_id:
            orders = orders.filter(user_id=user_id)
        return orders.update(status="expired", updated_at=timezone.now())

    @classmethod
    def create_order(
        cls,
        *,
        user: User,
        package: CreditPackage,
        metadata: dict | None = None,
        payment_provider: str = "",
    ) -> CreditRechargeOrder:
        if not package.is_active:
            raise ValueError("Package is not active")
        cls.expire_pending_orders(user_id=str(user.pk))
        if package.workspace_product_id:
            product_user = ProductInstallationService.ensure_product_user(
                workspace_product=package.workspace_product,
                account=user,
                source="auto",
            )
            credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
            workspace_product = package.workspace_product
        else:
            product_context = ProductInstallationService.bootstrap_account(user)
            product_user = product_context.product_user
            credit_account = product_context.credit_account
            workspace_product = product_context.workspace_product

        expires_at = timezone.now() + timezone.timedelta(minutes=cls.ORDER_EXPIRE_MINUTES)
        last_error: IntegrityError | None = None
        for _ in range(cls.ORDER_NO_CREATE_RETRIES):
            try:
                with db_transaction.atomic():
                    locked_user = User.objects.select_for_update().get(pk=user.pk)
                    if (
                        CreditRechargeOrder.objects.filter(user=locked_user, status="pending").count()
                        >= cls.MAX_PENDING_ORDERS_PER_USER
                    ):
                        raise ValueError("Too many pending recharge orders")
                    return CreditRechargeOrder.objects.create(
                        order_no=cls.generate_order_no(),
                        user=locked_user,
                        account=locked_user,
                        legacy_user=locked_user,
                        workspace_product=workspace_product,
                        product_user=product_user,
                        credit_account=credit_account,
                        package=package,
                        package_name=package.name,
                        package_type=package.package_type,
                        status="pending",
                        price_amount=package.price_amount,
                        price_currency=package.price_currency,
                        credit_amount=package.credit_amount,
                        request_count=package.request_count,
                        model_scope=package.model_scope,
                        valid_days=package.valid_days,
                        payment_provider=payment_provider or package.payment_provider,
                        expires_at=expires_at,
                        metadata=metadata or {},
                    )
            except IntegrityError as exc:
                last_error = exc
        raise ValueError("Failed to create a unique recharge order") from last_error

    @classmethod
    def create_subscription_order(
        cls,
        *,
        user: User,
        plan: Plan,
        workspace_product: WorkspaceProduct | None,
        price_amount,
        price_currency: str,
        metadata: dict | None = None,
        payment_provider: str = "paddle",
    ) -> CreditRechargeOrder:
        if not plan.is_active:
            raise ValueError("Plan is not active")
        cls.expire_pending_orders(user_id=str(user.pk))
        if workspace_product:
            product_user = ProductInstallationService.ensure_product_user(
                workspace_product=workspace_product,
                account=user,
                source="auto",
            )
            credit_account = ProductInstallationService.ensure_credit_account(product_user=product_user)
        else:
            product_context = ProductInstallationService.bootstrap_account(user)
            workspace_product = product_context.workspace_product
            product_user = product_context.product_user
            credit_account = product_context.credit_account

        expires_at = timezone.now() + timezone.timedelta(minutes=cls.ORDER_EXPIRE_MINUTES)
        last_error: IntegrityError | None = None
        for _ in range(cls.ORDER_NO_CREATE_RETRIES):
            try:
                with db_transaction.atomic():
                    locked_user = User.objects.select_for_update().get(pk=user.pk)
                    if (
                        CreditRechargeOrder.objects.filter(user=locked_user, status="pending").count()
                        >= cls.MAX_PENDING_ORDERS_PER_USER
                    ):
                        raise ValueError("Too many pending recharge orders")
                    return CreditRechargeOrder.objects.create(
                        order_no=cls.generate_order_no(),
                        user=locked_user,
                        account=locked_user,
                        legacy_user=locked_user,
                        workspace_product=workspace_product,
                        product_user=product_user,
                        credit_account=credit_account,
                        package=None,
                        package_name=plan.name,
                        package_type="subscription",
                        status="pending",
                        price_amount=price_amount,
                        price_currency=price_currency.upper(),
                        credit_amount=plan.monthly_credits,
                        request_count=0,
                        model_scope="*",
                        valid_days=None,
                        payment_provider=payment_provider,
                        expires_at=expires_at,
                        metadata=metadata or {},
                    )
            except IntegrityError as exc:
                last_error = exc
        raise ValueError("Failed to create a unique recharge order") from last_error

    @staticmethod
    def _expire_locked_order_if_needed(order: CreditRechargeOrder) -> bool:
        if order.status == "pending" and order.expires_at and order.expires_at <= timezone.now():
            order.status = "expired"
            order.save(update_fields=["status", "updated_at"])
            return True
        return False

    @staticmethod
    def _grant_locked_order(order: CreditRechargeOrder, operator: User | None = None) -> CreditRechargeOrder:
        product_context = None
        if not order.credit_account_id:
            product_context = ProductInstallationService.bootstrap_account(order.user, source="migration")
            order.account = order.account or order.user
            order.legacy_user = order.legacy_user or order.user
            order.workspace_product = order.workspace_product or product_context.workspace_product
            order.product_user = order.product_user or product_context.product_user
            order.credit_account = product_context.credit_account

        if order.credit_amount > 0:
            if order.credit_account_id:
                change = CreditAccountLedgerService.apply_credit_change(
                    credit_account_id=str(order.credit_account_id),
                    amount=order.credit_amount,
                    reason="credit_recharge",
                    source_type="recharge_order",
                    source_id=str(order.id),
                    idempotency_key=f"recharge_order:{order.id}",  # 使用订单ID作为主键
                    metadata={
                        "order_no": order.order_no,
                        "legacy_user_id": str(order.user_id),
                        "payment_provider": order.payment_provider or "",
                        "payment_trade_no": order.payment_trade_no or "",
                    },
                )
                Transaction.objects.get_or_create(
                    type="credit_recharge",
                    reference_type="recharge_order",
                    reference_id=str(order.id),
                    defaults={
                        "user": order.user,
                        "amount": order.credit_amount,
                        "payment_amount": order.price_amount,
                        "payment_currency": order.price_currency,
                        "payment_provider": order.payment_provider,
                        "payment_status": "paid",
                        "balance_before": change.before,
                        "balance_after": change.after,
                        "description": f"Recharge order {order.order_no}: {order.package_name}",
                        "operator": operator,
                    },
                )

        if order.request_count > 0:
            model_scope = normalize_model_scope(order.model_scope or "*")
            expires_at = None
            if order.valid_days:
                expires_at = timezone.now() + timezone.timedelta(days=order.valid_days)
            UserRequestQuota.objects.get_or_create(
                reference_type="recharge_order",
                reference_id=str(order.id),
                defaults={
                    "user": order.user,
                    "account": order.account or order.user,
                    "workspace_product": order.workspace_product,
                    "product_user": order.product_user,
                    "model_scope": model_scope,
                    "total_count": order.request_count,
                    "used_count": 0,
                    "remaining_count": order.request_count,
                    "starts_at": timezone.now(),
                    "expires_at": expires_at,
                    "status": "active",
                    "notes": f"Recharge order {order.order_no}: {order.package_name}",
                },
            )

        order.status = "granted"
        order.granted_at = order.granted_at or timezone.now()
        order.save(
            update_fields=[
                "account",
                "legacy_user",
                "workspace_product",
                "product_user",
                "credit_account",
                "status",
                "granted_at",
                "updated_at",
            ]
        )
        return order

    @staticmethod
    def mark_paid(
        *,
        order_id: str,
        operator: User | None = None,
        payment_provider: str = "manual",
        payment_trade_no: str = "",
    ) -> CreditRechargeOrder:
        with db_transaction.atomic():
            order = CreditRechargeOrder.objects.select_for_update().select_related("user").get(pk=order_id)
            if PackageGrantService._expire_locked_order_if_needed(order):
                raise ValueError("Order has expired")
            if order.status == "granted":
                return order
            if order.status != "pending":
                raise ValueError(f"Order cannot be paid from status {order.status}")
            order.status = "paid"
            order.payment_provider = payment_provider
            order.payment_trade_no = payment_trade_no
            order.paid_at = order.paid_at or timezone.now()
            order.save(update_fields=["status", "payment_provider", "payment_trade_no", "paid_at", "updated_at"])

            return PackageGrantService._grant_locked_order(order, operator=operator)

    @staticmethod
    def mark_paid_without_grant(
        *,
        order_id: str,
        payment_provider: str = "paddle",
        payment_trade_no: str = "",
    ) -> CreditRechargeOrder:
        with db_transaction.atomic():
            order = CreditRechargeOrder.objects.select_for_update().get(pk=order_id)
            if PackageGrantService._expire_locked_order_if_needed(order):
                raise ValueError("Order has expired")
            if order.status in {"paid", "granted"}:
                return order
            if order.status != "pending":
                raise ValueError(f"Order cannot be paid from status {order.status}")
            order.status = "paid"
            order.payment_provider = payment_provider
            order.payment_trade_no = payment_trade_no
            order.paid_at = order.paid_at or timezone.now()
            order.save(update_fields=["status", "payment_provider", "payment_trade_no", "paid_at", "updated_at"])
            return order

    @staticmethod
    def mark_granted(*, order_id: str) -> CreditRechargeOrder:
        with db_transaction.atomic():
            order = CreditRechargeOrder.objects.select_for_update().get(pk=order_id)
            if order.status == "granted":
                return order
            if order.status not in {"pending", "paid"}:
                raise ValueError(f"Order cannot be granted from status {order.status}")
            if order.status == "pending":
                order.paid_at = order.paid_at or timezone.now()
            order.status = "granted"
            order.granted_at = order.granted_at or timezone.now()
            order.save(update_fields=["status", "paid_at", "granted_at", "updated_at"])
            return order

    @staticmethod
    def grant_order(*, order_id: str, operator: User | None = None) -> CreditRechargeOrder:
        with db_transaction.atomic():
            order = CreditRechargeOrder.objects.select_for_update().select_related("user").get(pk=order_id)
            if PackageGrantService._expire_locked_order_if_needed(order):
                raise ValueError("Order has expired")
            if order.status == "granted":
                return order
            if order.status != "paid":
                raise ValueError("Only paid orders can be granted")

            return PackageGrantService._grant_locked_order(order, operator=operator)

    @staticmethod
    def cancel_order(*, order_id: str, user: User | None = None, operator: User | None = None) -> CreditRechargeOrder:
        with db_transaction.atomic():
            orders = CreditRechargeOrder.objects.select_for_update()
            if user is not None:
                orders = orders.filter(user=user)
            order = orders.get(pk=order_id)
            if PackageGrantService._expire_locked_order_if_needed(order):
                raise ValueError("Order has expired and cannot be cancelled")
            if order.status in {"cancelled", "expired"}:
                return order
            if order.status != "pending":
                raise ValueError(f"Order cannot be cancelled from status {order.status}")
            order.status = "cancelled"
            metadata = dict(order.metadata or {})
            metadata["cancelled_by"] = str(operator.pk if operator is not None else user.pk if user is not None else "")
            metadata["cancelled_at"] = timezone.now().isoformat()
            order.metadata = metadata
            order.save(update_fields=["status", "metadata", "updated_at"])
            return order
