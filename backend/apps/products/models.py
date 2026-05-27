"""Product catalog model pointers."""

from gateway.models import ModelPricing as GatewayModelPricing


class ModelPricing(GatewayModelPricing):
    class Meta:
        proxy = True
        app_label = "products"
        verbose_name = "model pricing"
        verbose_name_plural = "model pricing"

__all__ = ["ModelPricing"]
