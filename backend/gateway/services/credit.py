from __future__ import annotations

import secrets
from dataclasses import dataclass
from decimal import Decimal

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

            try:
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
            except IntegrityError:
                existing = Transaction.objects.get(
                    type=tx_type,
                    reference_type=reference_type,
                    reference_id=reference_id,
                )
                return BalanceChange(existing.balance_before, existing.balance_after, False)

            locked_user.balance = after
            locked_user.save(update_fields=["balance", "updated_at"])
            AccountStateService.set_balance(str(locked_user.pk), after)
            return BalanceChange(before, after, True)


class PackageGrantService:
    ORDER_EXPIRE_MINUTES = 30

    @staticmethod
    def generate_order_no() -> str:
        return f"CR{timezone.now():%Y%m%d%H%M%S}{secrets.token_hex(4).upper()}"

    @classmethod
    def create_order(cls, *, user: User, package: CreditPackage) -> CreditRechargeOrder:
        if not package.is_active:
            raise ValueError("Package is not active")
        expires_at = timezone.now() + timezone.timedelta(minutes=cls.ORDER_EXPIRE_MINUTES)
        return CreditRechargeOrder.objects.create(
            order_no=cls.generate_order_no(),
            user=user,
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

    @staticmethod
    def mark_paid(
        *,
        order_id: str,
        payment_provider: str = "manual",
        payment_trade_no: str = "",
    ) -> CreditRechargeOrder:
        with db_transaction.atomic():
            order = CreditRechargeOrder.objects.select_for_update().get(pk=order_id)
            if order.status in {"granted", "refunded"}:
                return order
            if order.status in {"cancelled", "expired"}:
                raise ValueError(f"Order cannot be paid from status {order.status}")
            order.status = "paid"
            order.payment_provider = payment_provider
            order.payment_trade_no = payment_trade_no
            order.paid_at = order.paid_at or timezone.now()
            order.save(update_fields=["status", "payment_provider", "payment_trade_no", "paid_at", "updated_at"])
            return order

    @staticmethod
    def grant_order(*, order_id: str, operator: User | None = None) -> CreditRechargeOrder:
        with db_transaction.atomic():
            order = CreditRechargeOrder.objects.select_for_update().select_related("user").get(pk=order_id)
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
                    user=order.user,
                    notes=f"Recharge order {order.order_no}: {order.package_name}",
                    defaults={
                        "model_scope": model_scope,
                        "total_count": order.request_count,
                        "used_count": 0,
                        "remaining_count": order.request_count,
                        "starts_at": timezone.now(),
                        "expires_at": expires_at,
                        "status": "active",
                    },
                )

            order.status = "granted"
            order.granted_at = order.granted_at or timezone.now()
            order.save(update_fields=["status", "granted_at", "updated_at"])
            return order
