from ninja import Schema


class BalanceIn(Schema):
    amount: str
    description: str = ""
    reference_id: str = ""


class TransactionOut(Schema):
    id: str
    type: str
    amount: str
    payment_amount: str = "0"
    payment_currency: str = ""
    base_amount_usd: str = "0"
    exchange_rate: str = "1"
    payment_provider: str | None = None
    payment_status: str | None = None
    balance_before: str
    balance_after: str
    description: str | None = None
    created_at: int | None = None


class TransactionPageOut(Schema):
    total: int
    page: int
    page_size: int
    items: list[TransactionOut]
