from django.apps import AppConfig
from django.db.models.signals import post_delete, post_save


def _invalidate_provider_runtime_state(sender, instance, **kwargs) -> None:
    from gateway.proxy import invalidate_provider_caches
    from gateway.services.key_pool import KeyPool

    provider_id = str(instance.pk)
    invalidate_provider_caches(provider_id)
    KeyPool.invalidate(provider_id)


def _invalidate_provider_key_runtime_state(sender, instance, **kwargs) -> None:
    from gateway.proxy import invalidate_provider_caches
    from gateway.services.key_pool import KeyPool

    provider_id = str(instance.provider_id)
    KeyPool.invalidate(provider_id)
    invalidate_provider_caches(provider_id)


def _invalidate_api_key_runtime_state(sender, instance, **kwargs) -> None:
    from gateway.proxy import invalidate_auth_cache

    key_hash = getattr(instance, "key_hash", "")
    if key_hash:
        invalidate_auth_cache(key_hash)


def _update_user_runtime_state(sender, instance, **kwargs) -> None:
    from apps.wallet.cache import AccountStateService

    AccountStateService.set_balance(str(instance.pk), instance.balance)


def _reload_model_mapping_cache(sender, instance, **kwargs) -> None:
    from gateway.proxy import invalidate_provider_caches
    from gateway.services.model_mapping import ModelMappingService

    ModelMappingService.reload()
    invalidate_provider_caches(str(instance.provider_id))


def _reload_cost_cache(sender, instance, **kwargs) -> None:
    from apps.billing.calculators import CostService

    CostService.reload()


class GatewayConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "gateway"
    verbose_name = "AI 网关"

    def ready(self) -> None:
        from apps.products.models import ModelPricing
        from apps.users.models import User
        from gateway.models import ApiKey, ModelMapping, Provider, ProviderHealth, ProviderKey
        from gateway.services.provider_state import ProviderStateManager

        ProviderStateManager.configure(30)

        post_save.connect(
            _invalidate_provider_runtime_state,
            sender=Provider,
            dispatch_uid="gateway.provider.post_save.invalidate_runtime_state",
        )
        post_delete.connect(
            _invalidate_provider_runtime_state,
            sender=Provider,
            dispatch_uid="gateway.provider.post_delete.invalidate_runtime_state",
        )
        post_save.connect(
            _invalidate_provider_runtime_state,
            sender=ProviderHealth,
            dispatch_uid="gateway.provider_health.post_save.invalidate_runtime_state",
        )
        post_delete.connect(
            _invalidate_provider_runtime_state,
            sender=ProviderHealth,
            dispatch_uid="gateway.provider_health.post_delete.invalidate_runtime_state",
        )
        post_save.connect(
            _invalidate_provider_key_runtime_state,
            sender=ProviderKey,
            dispatch_uid="gateway.provider_key.post_save.invalidate_runtime_state",
        )
        post_delete.connect(
            _invalidate_provider_key_runtime_state,
            sender=ProviderKey,
            dispatch_uid="gateway.provider_key.post_delete.invalidate_runtime_state",
        )
        post_save.connect(
            _invalidate_api_key_runtime_state,
            sender=ApiKey,
            dispatch_uid="gateway.api_key.post_save.invalidate_runtime_state",
        )
        post_delete.connect(
            _invalidate_api_key_runtime_state,
            sender=ApiKey,
            dispatch_uid="gateway.api_key.post_delete.invalidate_runtime_state",
        )
        post_save.connect(
            _update_user_runtime_state,
            sender=User,
            dispatch_uid="gateway.user.post_save.update_runtime_state",
        )
        post_save.connect(
            _reload_model_mapping_cache,
            sender=ModelMapping,
            dispatch_uid="gateway.model_mapping.post_save.reload_cache",
        )
        post_delete.connect(
            _reload_model_mapping_cache,
            sender=ModelMapping,
            dispatch_uid="gateway.model_mapping.post_delete.reload_cache",
        )
        post_save.connect(
            _reload_cost_cache,
            sender=ModelPricing,
            dispatch_uid="gateway.model_pricing.post_save.reload_cache",
        )
        post_delete.connect(
            _reload_cost_cache,
            sender=ModelPricing,
            dispatch_uid="gateway.model_pricing.post_delete.reload_cache",
        )
        # Start the background metrics writer thread when Django is ready.
        # This runs in both WSGI and ASGI modes.
        from gateway.services.metrics import start_writer

        start_writer()
