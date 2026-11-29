from cryptography.fernet import Fernet
from dishka import Provider, Scope, provide
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.repository import UnitOfWork
from app.domains.notifications.crypto import get_encryption_key
from app.domains.notifications.dispatch import NotificationDispatchService
from app.domains.notifications.gateway import HttpTelegramGateway, TelegramGateway
from app.domains.notifications.repository import NotificationRepository, SQLNotificationRepository
from app.domains.notifications.service import NotificationService


class NotificationProvider(Provider):
    @provide(scope=Scope.REQUEST)
    def provide_repository(self, session: AsyncSession) -> NotificationRepository:
        return SQLNotificationRepository(session)

    @provide(scope=Scope.REQUEST)
    def provide_service(
        self, repository: NotificationRepository, unit_of_work: UnitOfWork, settings: Settings
    ) -> NotificationService:
        return NotificationService(repository, unit_of_work, get_encryption_key(settings))

    gateway = provide(HttpTelegramGateway, provides=TelegramGateway, scope=Scope.APP)

    @provide(scope=Scope.REQUEST)
    def provide_dispatch_service(
        self,
        repository: NotificationRepository,
        unit_of_work: UnitOfWork,
        gateway: TelegramGateway,
        settings: Settings,
    ) -> NotificationDispatchService:
        return NotificationDispatchService(
            repository, unit_of_work, gateway, Fernet(get_encryption_key(settings).encode())
        )
