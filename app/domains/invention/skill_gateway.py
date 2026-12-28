from abc import ABC, abstractmethod

from pydantic import JsonValue, TypeAdapter

from app.contracts.invention_skills import InventionSkill
from app.core.cache import CacheService
from app.core.concurrency import gather_all
from app.domains.manufacturing.gateway import IndustryClient


class InventionSkillMetadata(ABC):
    @abstractmethod
    async def get_required_skills(self, blueprint_id: int) -> list[InventionSkill]: ...


class CachedInventionSkillMetadata(InventionSkillMetadata):
    def __init__(
        self, client: IndustryClient, cache: CacheService, base_url: str, ttl: int
    ) -> None:
        self._client, self._cache, self._base_url, self._ttl = (
            client,
            cache,
            base_url.rstrip("/"),
            ttl,
        )

    async def get_required_skills(self, blueprint_id: int) -> list[InventionSkill]:
        async def load() -> JsonValue:
            response = await self._client.request(
                "GET", f"{self._base_url}/blueprints/{blueprint_id}"
            )
            requirements = response.json()["activities"]["invention"]["required_skills"]

            async def get_name(skill_id: str) -> str:
                async def load_name() -> JsonValue:
                    result = await self._client.request("GET", f"{self._base_url}/types/{skill_id}")
                    return str(result.json()["name"]["en"]).lower().replace(" ", "_")

                return str(
                    await self._cache.get_or_load(
                        f"invention:skill-name:{skill_id}", load_name, self._ttl
                    )
                )

            return [
                str(InventionSkill(name))
                for name in await gather_all(get_name(key) for key in requirements)
                if name in {skill.value for skill in InventionSkill}
            ]

        data = await self._cache.get_or_load(
            f"invention:required-skills:{blueprint_id}", load, self._ttl
        )
        return TypeAdapter(list[InventionSkill]).validate_python(data)
