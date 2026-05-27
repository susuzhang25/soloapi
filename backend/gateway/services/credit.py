from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction as db_transaction
from django.utils import timezone

from gateway.models import CreditPackage, CreditRechargeOrder, Transaction, User, UserRequestQuota
from gateway.services.account_state import AccountStateService
from gateway.services.quota import normalize_model_scope


@dataclass(frozen=True)
class BalanceChange:
    before: Decimal
    after: Decimal
    changed: bool


class CreditLedgerService:
    @staticmethod
    def apply_balance_change(
        *,
        user_id: str,
        amount: Decimal,
        tx_type: str,
        description: str = "",
        operator: User | None = None,
        reference_type: str = "",
        reference_id: str = "",
        payment_amount: Decimal = Decimal("0"),
        payment_currency: str = "",
        payment_provider: str = "",
        payment_status: str = "",
    ) -> BalanceChange:
        with db_transaction.atomic():
            locked_user = User.objects.select_for_update().get(pk=user_id)
            before = locked_user.balance

            if reference_type and reference_id:
                existing = Transaction.objects.filter(
                    type=tx_type,
                    reference_type=reference_type,
                    reference_id=reference_id,
                ).first()
                if existing:
                    return BalanceChange(existing.balance_before, existing.balance_after, False)

            after = before + amount
            if after < 0:
                raise ValueError("Insufficient balance")

            Transaction.objects.create(
                user=locked_user,
                type=tx_type,
                amount=amount,
                payment_amount=payment_amount,
                payment_currency=payment_currency,
                payment_provider=payment_provider,
                payment_status=payment_status,
                balance_before=before,
                balance_after=after,
                description=description,
                operator=operator,
                reference_type=reference_type,
                reference_id=reference_id,
            )

            locked_user.balance = after
            locked_user.save(update_fields=["balance", "updated_at"])
            if not AccountStateService.set_balance(str(locked_user.pk), after):
                AccountStateService.invalidate(str(locked_user.pk))
            return BalanceChange(before, after, True)


class PackageGrantService:
    ORDER_EXPIRE_MINUTES = getattr(settings, "CREDIT_ORDER_EXPIRE_MINUTES", 30)
    MAX_PENDING_ORDERS_PER_USER = getattr(settings, "CREDIT_MAX_PENDING_ORDERS_PER_USER", 5)
    ORDER_NO_CREATE_RETRIES = 5
    ORDER_PREFIX = getattr(settings, "CREDIT_ORDER_PREFIX", "CR")

    @classmethod
    def generate_order_no(cls) -> str:
        return f"{cls.ORDER_PREFIX}{timezone.now():%Y%m%d%H%M%S%f}{uuid.uuid4().hex[:12].upper()}"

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
    def create_order(cls, *, user: User, package: CreditPackage) -> CreditRechargeOrder:
        if not package.is_active:
            raise ValueError("Package is not active")
        cls.expire_pending_orders(user_id=str(user.pk))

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
                        expires_at=expires_at,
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

            # Auto-grant upon payment confirmation
            if order.credit_amount > 0:
                CreditLedgerService.apply_balance_change(
                    user_id=str(order.user_id),
                    amount=order.credit_amount,
                    tx_type="credit_recharge",
                    description=f"Recharge order {order.order_no}: {order.package_name}",
                    operator=operator,
                    reference_type="recharge_order",
                    reference_id=str(order.id),
                    payment_amount=order.price_amount,
                    payment_currency=order.price_currency,
                    payment_provider=order.payment_provider,
                    payment_status="paid",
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
            order.save(update_fields=["status", "granted_at", "updated_at"])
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

            if order.credit_amount > 0:
                CreditLedgerService.apply_balance_change(
                    user_id=str(order.user_id),
                    amount=order.credit_amount,
                    tx_type="credit_recharge",
                    description=f"Recharge order {order.order_no}: {order.package_name}",
                    operator=operator,
                    reference_type="recharge_order",
                    reference_id=str(order.id),
                    payment_amount=order.price_amount,
                    payment_currency=order.price_currency,
                    payment_provider=order.payment_provider,
                    payment_status="paid",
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
            order.save(update_fields=["status", "granted_at", "updated_at"])
            return order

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
