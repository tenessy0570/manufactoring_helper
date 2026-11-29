import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography.fernet import Fernet

from app.core.application_errors import ApplicationError, ErrorKind
from app.core.repository import UnitOfWork
from app.domains.notifications.models import (
    DelayUnit,
    Notification,
    NotificationInput,
    NotificationStatus,
    TelegramSettingsInput,
    TelegramSettingsView,
)
from app.domains.notifications.repository import NotificationRepository


class NotificationService:
    def __init__(
        self, repository: NotificationRepository, unit_of_work: UnitOfWork, encryption_key: str
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work
        self._key = encryption_key

    def get_cipher(self) -> Fernet:
        if not self._key:
            raise ApplicationError(
                ErrorKind.INVALID_OPERATION,
                "Telegram notifications are not configured on this server.",
            )
        return Fernet(self._key.encode())

    async def get_settings(self, user_id: UUID) -> TelegramSettingsView:
        stored = await self._repository.get_settings(user_id)
        return (
            TelegramSettingsView(chat_id=stored[0], token_saved=True)
            if stored
            else TelegramSettingsView()
        )

    async def save_settings(
        self, user_id: UUID, data: TelegramSettingsInput
    ) -> TelegramSettingsView:
        cipher = self.get_cipher()
        if data.bot_token and not re.fullmatch(
            r"[0-9]+:[A-Za-z0-9_-]+", data.bot_token.get_secret_value()
        ):
            raise ApplicationError(ErrorKind.INVALID_INPUT, "Invalid bot token format.")
        previous = await self._repository.get_settings(user_id)
        if data.bot_token is None and previous is None:
            raise ApplicationError(ErrorKind.INVALID_INPUT, "Enter your bot token.")
        token = (
            cipher.encrypt(data.bot_token.get_secret_value().encode()).decode()
            if data.bot_token
            else previous[1]
            if previous
            else ""
        )
        await self._repository.save_settings(user_id, data.chat_id, token)
        await self._unit_of_work.commit()
        return await self.get_settings(user_id)

    async def create(self, user_id: UUID, data: NotificationInput) -> Notification:
        self.get_cipher()
        if await self._repository.get_settings(user_id) is None:
            raise ApplicationError(
                ErrorKind.INVALID_OPERATION, "Configure Telegram in My account first."
            )
        now = datetime.now(UTC)
        seconds = data.delay * (3600 if data.unit == DelayUnit.HOURS else 60)
        if seconds > 366 * 86400:
            raise ApplicationError(ErrorKind.INVALID_INPUT, "Delay cannot exceed one year.")
        item = Notification(
            id=uuid4(),
            text=data.text,
            scheduled_at=now + timedelta(seconds=seconds),
            created_at=now,
            status=NotificationStatus.PENDING,
        )
        await self._repository.save(user_id, item)
        await self._unit_of_work.commit()
        return item

    async def find(self, user_id: UUID) -> list[Notification]:
        return await self._repository.find(user_id)

    async def cancel(self, user_id: UUID, item_id: UUID) -> None:
        item = await self._repository.get(user_id, item_id)
        if item is None:
            raise ApplicationError(ErrorKind.NOT_FOUND, "Notification not found.")
        if item.status != NotificationStatus.PENDING:
            raise ApplicationError(
                ErrorKind.CONFLICT, "Only pending notifications can be cancelled."
            )
        item.status = NotificationStatus.CANCELLED
        await self._repository.save(user_id, item)
        await self._unit_of_work.commit()
