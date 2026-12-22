from uuid import UUID

from app.core.repository import UnitOfWork
from app.domains.accounts.models import InventionSkills
from app.domains.accounts.skill_repository import InventionSkillsRepository


class InventionSkillsService:
    def __init__(self, repository: InventionSkillsRepository, unit_of_work: UnitOfWork) -> None:
        self._repository, self._unit_of_work = repository, unit_of_work

    async def get_skills(self, user_id: UUID) -> InventionSkills:
        return await self._repository.get(user_id) or InventionSkills()

    async def save_skills(self, user_id: UUID, skills: InventionSkills) -> InventionSkills:
        try:
            await self._repository.save(user_id, skills)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return skills
