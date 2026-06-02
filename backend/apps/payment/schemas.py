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
    stripe_enabled: bool = False
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_currency: str = "USD"
    alipay_enabled: bool = False
    alipay_app_id: str = ""
    alipay_private_key: str = ""
    alipay_public_key: str = ""
    alipay_gateway_url: str = ""
    wechat_pay_enabled: bool = False
    wechat_pay_app_id: str = ""
    wechat_pay_mch_id: str = ""
    wechat_pay_api_v3_key: str = ""
    wechat_pay_cert_serial_no: str = ""
    wechat_pay_private_key: str = ""
    wechat_pay_platform_public_key: str = ""
    wechat_pay_platform_public_key_id: str = ""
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
    stripe_enabled: bool | None = None
    stripe_secret_key: str | None = None
    stripe_webhook_secret: str | None = None
    stripe_price_currency: str | None = None
    alipay_enabled: bool | None = None
    alipay_app_id: str | None = None
    alipay_private_key: str | None = None
    alipay_public_key: str | None = None
    alipay_gateway_url: str | None = None
    wechat_pay_enabled: bool | None = None
    wechat_pay_app_id: str | None = None
    wechat_pay_mch_id: str | None = None
    wechat_pay_api_v3_key: str | None = None
    wechat_pay_cert_serial_no: str | None = None
    wechat_pay_private_key: str | None = None
    wechat_pay_platform_public_key: str | None = None
    wechat_pay_platform_public_key_id: str | None = None


class LoginSettingsOut(Schema):
    email_login_enabled: bool = True
    email_registration_enabled: bool = True
    email_code_login_enabled: bool = True
    smtp_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_from_name: str = "SoloAPI"
    smtp_encryption: str = "starttls"
    google_login_enabled: bool = False
    google_client_ids: str = ""
    github_login_enabled: bool = False
    github_client_id: str = ""
    github_client_secret: str = ""
    updated_at: str = ""


class LoginSettingsIn(Schema):
    email_login_enabled: bool | None = None
    email_registration_enabled: bool | None = None
    email_code_login_enabled: bool | None = None
    smtp_enabled: bool | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str | None = None
    smtp_encryption: str | None = None
    google_login_enabled: bool | None = None
    google_client_ids: str | None = None
    github_login_enabled: bool | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None


class PublicGoogleLoginSettingsOut(Schema):
    enabled: bool = False
    client_id: str = ""


class GoogleLoginIn(Schema):
    credential: str


class PublicGithubLoginSettingsOut(Schema):
    enabled: bool = False
    client_id: str = ""


class GithubLoginIn(Schema):
    code: str


class LoginSettingsTestEmailIn(Schema):
    recipient: str
