from pydantic import JsonValue

from app.core.cache import CacheService
from app.domains.catalog.gateway import CatalogGateway


class ComponentTechnologyService:
    def __init__(self, gateway: CatalogGateway, cache: CacheService, ttl_seconds: int) -> None:
        self._gateway, self._cache, self._ttl_seconds = gateway, cache, ttl_seconds

    async def get_meta_group_id(self, type_id: int) -> int | None:
        async def load() -> JsonValue:
            return await self._gateway.get_component_meta_group_id(type_id)

        value = await self._cache.get_or_load(
            f"component-technology:v1:{type_id}", load, self._ttl_seconds
        )
        return int(value) if isinstance(value, int) else None
