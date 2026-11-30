from dishka import Provider, Scope, provide
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.repository import UnitOfWork
from app.domains.accounts.preferences import ProductionDefaultsService
from app.domains.catalog.repository import ItemTypeRepository
from app.domains.catalog.technology import ComponentTechnologyService
from app.domains.production.chain import ProductionChainService
from app.domains.production.repository import ProductionRepository, SQLProductionRepository
from app.domains.production.service import ProductionEstimateService, ProductionService


class ProductionProvider(Provider):
    @provide(scope=Scope.REQUEST)
    def provide_repository(self, session: AsyncSession) -> ProductionRepository:
        return SQLProductionRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_service(
        self,
        repository: ProductionRepository,
        catalog: ItemTypeRepository,
        unit_of_work: UnitOfWork,
        technology: ComponentTechnologyService,
        production_defaults: ProductionDefaultsService,
    ) -> ProductionService:
        return ProductionService(repository, catalog, unit_of_work, technology, production_defaults)

    estimate = provide(ProductionEstimateService, scope=Scope.REQUEST)
    chain = provide(ProductionChainService, scope=Scope.REQUEST)
