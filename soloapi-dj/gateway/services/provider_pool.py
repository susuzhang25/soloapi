from gateway.models import Provider


class ProviderPool:
    @classmethod
    def get_enabled_providers(cls) -> list[Provider]:
        return list(Provider.objects.filter(is_enabled=True).order_by("sort_index", "name"))

    @classmethod
    def get_providers_for_model(cls, model: str) -> list[Provider]:
        return list(
            Provider.objects.filter(
                is_enabled=True,
                supported_models__contains=[model],
            ).order_by("-weight", "sort_index")
        )

    @classmethod
    def get_failover_providers(cls) -> list[Provider]:
        return list(
            Provider.objects.filter(
                is_enabled=True,
                in_failover_queue=True,
            ).order_by("-weight", "sort_index")
        )
