from django.db import models


class PaymentSettings(models.Model):
    """Payment provider configuration owned by the payment app."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    mbd_enabled = models.BooleanField(default=False)
    mbd_app_id = models.CharField(max_length=64, blank=True, default="")
    mbd_app_key = models.CharField(max_length=128, blank=True, default="")
    lemonsqueezy_enabled = models.BooleanField(default=False)
    lemonsqueezy_api_key = models.CharField(max_length=255, blank=True, default="")
    lemonsqueezy_signing_secret = models.CharField(max_length=255, blank=True, default="")
    lemonsqueezy_store_id = models.CharField(max_length=64, blank=True, default="")
    lemonsqueezy_variant_id = models.CharField(max_length=64, blank=True, default="")
    lemonsqueezy_test_mode = models.BooleanField(default=False)
    google_login_enabled = models.BooleanField(default=False)
    google_client_ids = models.TextField(blank=True, default="")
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
