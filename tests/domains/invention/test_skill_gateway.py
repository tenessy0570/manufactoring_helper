from unittest.mock import AsyncMock

import httpx

from app.contracts.invention_skills import InventionSkill
from app.core.cache import CacheService
from app.core.cache.memory import MemoryCache
from app.domains.invention.skill_gateway import CachedInventionSkillMetadata
from app.domains.manufacturing.gateway import IndustryClient


async def test_metadata_ignores_job_requirements_that_do_not_affect_chance() -> None:
    payloads = {
        "https://example.test/blueprints/1": {
            "activities": {"invention": {"required_skills": {"1": 1, "2": 1, "3": 1}}}
        },
        "https://example.test/types/1": {"name": {"en": "High Energy Physics"}},
        "https://example.test/types/2": {"name": {"en": "Laser Physics"}},
        "https://example.test/types/3": {"name": {"en": "Capital Ship Construction"}},
    }
    client = AsyncMock(spec=IndustryClient)

    async def respond(method: str, url: str) -> httpx.Response:
        return httpx.Response(200, json=payloads[url])

    client.request.side_effect = respond
    gateway = CachedInventionSkillMetadata(
        client, CacheService(MemoryCache(100)), "https://example.test", 60
    )
    expected = [InventionSkill.HIGH_ENERGY_PHYSICS, InventionSkill.LASER_PHYSICS]
    assert await gateway.get_required_skills(1) == expected
    assert await gateway.get_required_skills(1) == expected
    assert client.request.await_count == 4
