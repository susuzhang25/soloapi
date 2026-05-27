"""Wallet domain model pointers."""

from gateway.models import Transaction as GatewayTransaction


class Transaction(GatewayTransaction):
    class Meta:
        proxy = True
        app_label = "wallet"
        verbose_name = "transaction"
        verbose_name_plural = "transactions"

__all__ = ["Transaction"]
