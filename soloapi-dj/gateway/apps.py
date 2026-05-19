from django.apps import AppConfig


class GatewayConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "gateway"
    verbose_name = "SoloAPI Gateway"

    def ready(self) -> None:
        # Start the background metrics writer thread when Django is ready.
        # This runs in both WSGI and ASGI modes.
        from gateway.services.metrics import start_writer
        start_writer()
