from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.accounts.tables import UserTable
from app.domains.notifications.models import Notification, NotificationStatus
from app.domains.notifications.tables import NotificationTable, TelegramSettingsTable


class NotificationRepository(ABC):
    @abstractmethod
    async def get_settings(self, user_id: UUID) -> tuple[str, str] | None: ...

    @abstractmethod
    async def save_settings(self, user_id: UUID, chat_id: str, encrypted_token: str) -> None: ...

    @abstractmethod
    async def find(self, user_id: UUID) -> list[Notification]: ...

    @abstractmethod
    async def save(self, user_id: UUID, item: Notification) -> None: ...

    @abstractmethod
    async def get(self, user_id: UUID, item_id: UUID) -> Notification | None: ...

    @abstractmethod
    async def recover_interrupted(self, before: datetime) -> None: ...

    @abstractmethod
    async def get_next_due(
        self, now: datetime, last_attempt_before: datetime
    ) -> tuple[UUID, Notification] | None: ...


class SQLNotificationRepository(NotificationRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_settings(self, user_id: UUID) -> tuple[str, str] | None:
        row = await self._session.get(TelegramSettingsTable, user_id)
        return (row.chat_id, row.encrypted_token) if row else None

    async def save_settings(self, user_id: UUID, chat_id: str, encrypted_token: str) -> None:
        await self._session.merge(
            TelegramSettingsTable(user_id=user_id, chat_id=chat_id, encrypted_token=encrypted_token)
        )
        await self._session.flush()

    async def find(self, user_id: UUID) -> list[Notification]:
        rows = await self._session.scalars(
            select(NotificationTable)
            .where(NotificationTable.user_id == user_id)
            .order_by(NotificationTable.created_at.desc())
            .limit(100)
        )
        return [Notification.model_validate(row, from_attributes=True) for row in rows]

    async def save(self, user_id: UUID, item: Notification) -> None:
        await self._session.merge(NotificationTable(user_id=user_id, **item.model_dump()))
        await self._session.flush()

    async def get(self, user_id: UUID, item_id: UUID) -> Notification | None:
        row = await self._session.scalar(
            select(NotificationTable)
            .where(NotificationTable.user_id == user_id, NotificationTable.id == item_id)
            .with_for_update()
        )
        return Notification.model_validate(row, from_attributes=True) if row else None

    async def recover_interrupted(self, before: datetime) -> None:
        await self._session.execute(
            update(NotificationTable)
            .where(
                NotificationTable.status == NotificationStatus.SENDING,
                NotificationTable.last_attempt_at < before,
            )
            .values(
                status=NotificationStatus.UNCERTAIN,
                error="Delivery outcome unknown after interrupted send.",
            )
        )
        await self._session.flush()

    async def get_next_due(
        self, now: datetime, last_attempt_before: datetime
    ) -> tuple[UUID, Notification] | None:
        row = await self._session.scalar(
            select(NotificationTable)
            .join(UserTable, UserTable.id == NotificationTable.user_id)
            .where(
                UserTable.is_active.is_(True),
                NotificationTable.status == NotificationStatus.PENDING,
                NotificationTable.sent_at.is_(None),
                NotificationTable.scheduled_at <= now,
                or_(
                    NotificationTable.last_attempt_at.is_(None),
                    NotificationTable.last_attempt_at <= last_attempt_before,
                ),
            )
            .order_by(NotificationTable.scheduled_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        return (
            (row.user_id, Notification.model_validate(row, from_attributes=True)) if row else None
        )
