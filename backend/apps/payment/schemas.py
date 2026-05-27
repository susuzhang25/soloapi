from ninja import Schema


class PayOrderIn(Schema):
    payway: str = "wx"


class PaymentSettingsOut(Schema):
    mbd_enabled: bool = False
    mbd_app_id: str = ""
    mbd_app_key: str = ""
    updated_at: str = ""


class PaymentSettingsIn(Schema):
    mbd_enabled: bool | None = None
    mbd_app_id: str | None = None
    mbd_app_key: str | None = None
