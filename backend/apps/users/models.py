"""Users domain model pointer."""

from gateway.models import User as GatewayUser


class User(GatewayUser):
    class Meta:
        proxy = True
        app_label = "users"
        verbose_name = "user"
        verbose_name_plural = "users"

__all__ = ["User"]
