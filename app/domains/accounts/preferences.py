from uuid import UUID

from app.core.repository import UnitOfWork
from app.domains.accounts.models import ProductionDefaults
from app.domains.accounts.preferences_repository import ProductionDefaultsRepository


class ProductionDefaultsService:
    def __init__(self, repository: ProductionDefaultsRepository, unit_of_work: UnitOfWork) -> None:
        self._repository, self._unit_of_work = repository, unit_of_work

    async def get_defaults(self, user_id: UUID) -> ProductionDefaults:
        return await self._repository.get(user_id) or ProductionDefaults()

    async def save_defaults(self, user_id: UUID, data: ProductionDefaults) -> ProductionDefaults:
        try:
            await self._repository.save(user_id, data)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return data
