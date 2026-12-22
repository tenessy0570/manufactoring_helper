from abc import ABC, abstractmethod
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.accounts.models import InventionSkills
from app.domains.accounts.tables import InventionSkillsTable


class InventionSkillsRepository(ABC):
    @abstractmethod
    async def get(self, user_id: UUID) -> InventionSkills | None: ...

    @abstractmethod
    async def save(self, user_id: UUID, skills: InventionSkills) -> None: ...


class SQLInventionSkillsRepository(InventionSkillsRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: UUID) -> InventionSkills | None:
        row = await self._session.get(InventionSkillsTable, user_id, populate_existing=True)
        return None if row is None else InventionSkills.model_validate({"levels": row.levels})

    async def save(self, user_id: UUID, skills: InventionSkills) -> None:
        await self._session.merge(
            InventionSkillsTable(user_id=user_id, levels=skills.model_dump(mode="json")["levels"])
        )
        await self._session.flush()
