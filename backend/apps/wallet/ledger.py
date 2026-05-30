from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError
from django.db import transaction as db_transaction
from django.db.models import F
from django.utils import timezone

from apps.users.models import User
from apps.wallet.cache import AccountStateService
from apps.wallet.models import CreditAccount, CreditLedgerEntry, Transaction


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


class CreditAccountLedgerService:
    @staticmethod
    def apply_credit_change(
        *,
        credit_account_id: str,
        amount: Decimal,
        reason: str,
        source_type: str,
        source_id: str,
        idempotency_key: str,
        metadata: dict | None = None,
        allow_negative: bool = False,
    ) -> BalanceChange:
        try:
            with db_transaction.atomic():
                existing = CreditLedgerEntry.objects.filter(idempotency_key=idempotency_key).first()
                if existing:
                    return BalanceChange(existing.balance_before, existing.balance_after, False)

                credit_account = CreditAccount.objects.select_for_update().get(pk=credit_account_id)
                before = credit_account.balance
                after = before + amount
                if after < 0 and not allow_negative:
                    raise ValueError("Insufficient balance")

                CreditLedgerEntry.objects.create(
                    credit_account=credit_account,
                    direction="credit" if amount >= 0 else "debit",
                    amount=abs(amount),
                    balance_before=before,
                    balance_after=after,
                    reason=reason,
                    source_type=source_type,
                    source_id=source_id,
                    idempotency_key=idempotency_key,
                    metadata=metadata or {},
                )
                CreditAccount.objects.filter(pk=credit_account.pk).update(
                    balance=after,
                    version=F("version") + 1,
                    updated_at=timezone.now(),
                )
                return BalanceChange(before, after, True)
        except IntegrityError:
            existing = CreditLedgerEntry.objects.filter(idempotency_key=idempotency_key).first()
            if existing:
                return BalanceChange(existing.balance_before, existing.balance_after, False)
            raise
