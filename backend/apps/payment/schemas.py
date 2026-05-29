from ninja import Schema


class PayOrderIn(Schema):
    payway: str = "wx"
    openid: str | None = None


class PaymentSettingsOut(Schema):
    mbd_enabled: bool = False
    mbd_app_id: str = ""
    mbd_app_key: str = ""
    lemonsqueezy_enabled: bool = False
    lemonsqueezy_api_key: str = ""
    lemonsqueezy_signing_secret: str = ""
    lemonsqueezy_store_id: str = ""
    lemonsqueezy_variant_id: str = ""
    lemonsqueezy_test_mode: bool = False
    updated_at: str = ""


class PaymentSettingsIn(Schema):
    mbd_enabled: bool | None = None
    mbd_app_id: str | None = None
    mbd_app_key: str | None = None
    lemonsqueezy_enabled: bool | None = None
    lemonsqueezy_api_key: str | None = None
    lemonsqueezy_signing_secret: str | None = None
    lemonsqueezy_store_id: str | None = None
    lemonsqueezy_variant_id: str | None = None
    lemonsqueezy_test_mode: bool | None = None


class LoginSettingsOut(Schema):
    google_login_enabled: bool = False
    google_client_ids: str = ""
    updated_at: str = ""


class LoginSettingsIn(Schema):
    google_login_enabled: bool | None = None
    google_client_ids: str | None = None


class PublicGoogleLoginSettingsOut(Schema):
    enabled: bool = False
    client_id: str = ""


class GoogleLoginIn(Schema):
    credential: str
