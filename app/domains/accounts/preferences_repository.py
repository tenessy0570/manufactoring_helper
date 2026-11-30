from abc import ABC, abstractmethod
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.accounts.models import ProductionDefaults
from app.domains.accounts.tables import ProductionDefaultsTable


class ProductionDefaultsRepository(ABC):
    @abstractmethod
    async def get(self, user_id: UUID) -> ProductionDefaults | None: ...

    @abstractmethod
    async def save(self, user_id: UUID, data: ProductionDefaults) -> None: ...


class SQLProductionDefaultsRepository(ProductionDefaultsRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, user_id: UUID) -> ProductionDefaults | None:
        row = await self._session.get(ProductionDefaultsTable, user_id, populate_existing=True)
        return None if row is None else ProductionDefaults.model_validate(row, from_attributes=True)

    async def save(self, user_id: UUID, data: ProductionDefaults) -> None:
        await self._session.merge(ProductionDefaultsTable(user_id=user_id, **data.model_dump()))
        await self._session.flush()
