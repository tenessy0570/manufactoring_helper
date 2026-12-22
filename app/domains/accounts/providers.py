from dishka import Provider, Scope, provide
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.repository import UnitOfWork
from app.domains.accounts.invention_skills import InventionSkillsService
from app.domains.accounts.limiter import LoginLimiter, RedisLoginLimiter
from app.domains.accounts.preferences import ProductionDefaultsService
from app.domains.accounts.preferences_repository import (
    ProductionDefaultsRepository,
    SQLProductionDefaultsRepository,
)
from app.domains.accounts.repository import AccountRepository, SQLAccountRepository
from app.domains.accounts.service import AccountService
from app.domains.accounts.skill_repository import (
    InventionSkillsRepository,
    SQLInventionSkillsRepository,
)


class AccountProvider(Provider):
    @provide(scope=Scope.REQUEST)
    def provide_invention_skills_repository(
        self, session: AsyncSession
    ) -> InventionSkillsRepository:
        return SQLInventionSkillsRepository(session)

    invention_skills = provide(InventionSkillsService, scope=Scope.REQUEST)

    @provide(scope=Scope.REQUEST)
    def provide_production_defaults_repository(
        self, session: AsyncSession
    ) -> ProductionDefaultsRepository:
        return SQLProductionDefaultsRepository(session)

    production_defaults = provide(ProductionDefaultsService, scope=Scope.REQUEST)

    @provide(scope=Scope.REQUEST)
    def provide_repository(self, session: AsyncSession) -> AccountRepository:
        return SQLAccountRepository(session)

    @provide(scope=Scope.APP)
    def provide_login_limiter(self, redis: Redis) -> LoginLimiter:
        return RedisLoginLimiter(redis)

    @provide(scope=Scope.REQUEST)
    def provide_service(
        self,
        repository: AccountRepository,
        unit_of_work: UnitOfWork,
        limiter: LoginLimiter,
        settings: Settings,
    ) -> AccountService:
        return AccountService(repository, unit_of_work, limiter, settings.session_ttl_seconds)
