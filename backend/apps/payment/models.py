from django.db import models


class PaymentSettings(models.Model):
    """Payment provider configuration owned by the payment app."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    mbd_enabled = models.BooleanField(default=False)
    mbd_app_id = models.CharField(max_length=64, blank=True, default="")
    mbd_app_key = models.CharField(max_length=128, blank=True, default="")
    paddle_enabled = models.BooleanField(default=False)
    paddle_api_key = models.CharField(max_length=255, blank=True, default="")
    paddle_client_token = models.CharField(max_length=255, blank=True, default="")
    paddle_webhook_secret = models.CharField(max_length=255, blank=True, default="")
    paddle_sandbox = models.BooleanField(default=False)
    stripe_enabled = models.BooleanField(default=False)
    stripe_secret_key = models.CharField(max_length=255, blank=True, default="")
    stripe_webhook_secret = models.CharField(max_length=255, blank=True, default="")
    stripe_price_currency = models.CharField(max_length=10, blank=True, default="USD")
    alipay_enabled = models.BooleanField(default=False)
    alipay_app_id = models.CharField(max_length=64, blank=True, default="")
    alipay_private_key = models.TextField(blank=True, default="")
    alipay_public_key = models.TextField(blank=True, default="")
    alipay_gateway_url = models.CharField(max_length=255, blank=True, default="https://openapi.alipay.com/gateway.do")
    wechat_pay_enabled = models.BooleanField(default=False)
    wechat_pay_app_id = models.CharField(max_length=64, blank=True, default="")
    wechat_pay_mch_id = models.CharField(max_length=64, blank=True, default="")
    wechat_pay_api_v3_key = models.CharField(max_length=64, blank=True, default="")
    wechat_pay_cert_serial_no = models.CharField(max_length=128, blank=True, default="")
    wechat_pay_private_key = models.TextField(blank=True, default="")
    wechat_pay_platform_public_key = models.TextField(blank=True, default="")
    wechat_pay_platform_public_key_id = models.CharField(max_length=128, blank=True, default="")
    google_login_enabled = models.BooleanField(default=False)
    google_client_ids = models.TextField(blank=True, default="")
    google_client_secret = models.CharField(max_length=255, blank=True, default="")
    github_login_enabled = models.BooleanField(default=False)
    github_client_id = models.CharField(max_length=128, blank=True, default="")
    github_client_secret = models.CharField(max_length=255, blank=True, default="")
    email_login_enabled = models.BooleanField(default=True)
    email_registration_enabled = models.BooleanField(default=True)
    email_code_login_enabled = models.BooleanField(default=True)
    resend_enabled = models.BooleanField(default=False)
    resend_api_key = models.CharField(max_length=255, blank=True, default="")
    resend_from_email = models.EmailField(blank=True, default="")
    resend_from_name = models.CharField(max_length=100, blank=True, default="SoloAPI")
    smtp_enabled = models.BooleanField(default=False)
    smtp_host = models.CharField(max_length=255, blank=True, default="")
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_username = models.CharField(max_length=255, blank=True, default="")
    smtp_password = models.CharField(max_length=255, blank=True, default="")
    smtp_from_email = models.EmailField(blank=True, default="")
    smtp_from_name = models.CharField(max_length=100, blank=True, default="SoloAPI")
    smtp_encryption = models.CharField(max_length=20, blank=True, default="starttls")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payment_settings"
        verbose_name = "Payment settings"
        verbose_name_plural = verbose_name

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @classmethod
    def load_with_gateway_fallback(cls):
        obj = cls.load()
        from gateway.models import GatewaySettings

        gateway_settings = GatewaySettings.load()
        if obj.mbd_enabled or obj.mbd_app_id or obj.mbd_app_key:
            if not obj.mbd_app_id:
                obj.mbd_app_id = gateway_settings.mbd_app_id
            if not obj.mbd_app_key and obj.mbd_app_id == gateway_settings.mbd_app_id:
                obj.mbd_app_key = gateway_settings.mbd_app_key
            return obj

        obj.mbd_enabled = gateway_settings.mbd_enabled
        obj.mbd_app_id = gateway_settings.mbd_app_id
        obj.mbd_app_key = gateway_settings.mbd_app_key
        return obj

    def __str__(self):
        return f"PaymentSettings (updated {self.updated_at})"


from apps.billing.models import CreditRechargeOrder  # noqa: E402

__all__ = [
    "CreditRechargeOrder",
    "PaymentSettings",
]
