from unittest.mock import AsyncMock

import pytest

from app.core.cache import CacheService, MemoryCache
from app.domains.catalog.gateway import CatalogGateway, EsiEverefCatalogGateway
from app.domains.catalog.technology import ComponentTechnologyService
from app.infrastructure.esi import EsiClient
from app.infrastructure.everef import EverefClient


@pytest.mark.parametrize(("payload", "expected"), [({}, 1), ({"meta_group_id": 2}, 2)])
async def test_component_metadata_distinguishes_standard_and_invented_types(
    payload: dict[str, int], expected: int
) -> None:
    reference = AsyncMock(spec=EverefClient)
    reference.get_json.return_value = payload
    gateway = EsiEverefCatalogGateway(AsyncMock(spec=EsiClient), reference)
    assert await gateway.get_component_meta_group_id(11554) == expected


async def test_component_technology_is_cached_between_calculations() -> None:
    gateway = AsyncMock(spec=CatalogGateway)
    gateway.get_component_meta_group_id.return_value = 1
    service = ComponentTechnologyService(gateway, CacheService(MemoryCache(max_items=100)), 3600)
    assert await service.get_meta_group_id(11554) == 1
    assert await service.get_meta_group_id(11554) == 1
    gateway.get_component_meta_group_id.assert_awaited_once_with(11554)
