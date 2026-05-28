from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class CheckoutResult:
    pay_url: str = ""
    pay_html: str = ""


class BasePaymentProvider(ABC):
    @abstractmethod
    def create_checkout(
        self,
        *,
        order_no,
        amount,
        currency,
        description,
        payway,
        return_url="",
        openid=None,
    ) -> CheckoutResult: ...

    @abstractmethod
    def verify_webhook(self, data: dict) -> bool: ...

    @abstractmethod
    def parse_webhook(self, data: dict) -> dict:
        """Return {"order_no": str, "trade_no": str, "payway": str, "provider": str}."""
        ...
