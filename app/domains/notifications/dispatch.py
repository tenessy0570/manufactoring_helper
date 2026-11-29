from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from cryptography.fernet import Fernet

from app.core.repository import UnitOfWork
from app.domains.notifications.gateway import TelegramGateway
from app.domains.notifications.models import DeliveryStatus, NotificationStatus
from app.domains.notifications.repository import NotificationRepository


class NotificationDispatchService:
    def __init__(
        self,
        repository: NotificationRepository,
        unit_of_work: UnitOfWork,
        gateway: TelegramGateway,
        cipher: Fernet,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repository = repository
        self._unit_of_work = unit_of_work
        self._gateway = gateway
        self._cipher = cipher
        self._clock = clock

    async def dispatch_one(self) -> bool:
        try:
            return await self._dispatch_one()
        except BaseException:
            await self._unit_of_work.rollback()
            raise

    async def _dispatch_one(self) -> bool:
        now = self._clock()
        await self._repository.recover_interrupted(now - timedelta(minutes=5))
        claimed = await self._repository.get_next_due(now, now - timedelta(seconds=30))
        if claimed is None:
            await self._unit_of_work.commit()
            return False
        user_id, item = claimed
        settings = await self._repository.get_settings(user_id)
        if settings is None:
            item.status = NotificationStatus.FAILED
            item.error = "Telegram settings unavailable."
            await self._repository.save(user_id, item)
            await self._unit_of_work.commit()
            return True
        try:
            token = self._cipher.decrypt(settings[1].encode()).decode()
        except Exception:
            item.status = NotificationStatus.FAILED
            item.error = "Telegram credentials could not be read."
            await self._repository.save(user_id, item)
            await self._unit_of_work.commit()
            return True
        item.status = NotificationStatus.SENDING
        item.last_attempt_at = now
        await self._repository.save(user_id, item)
        # Persist the claim before network I/O so another dispatcher cannot send it.
        await self._unit_of_work.commit()
        result = await self._gateway.send_message(token, settings[0], item.text)
        if result.status == DeliveryStatus.SENT:
            item.status = NotificationStatus.SENT
            item.sent_at = self._clock()
            item.error = None
        elif result.status in (DeliveryStatus.RATE_LIMITED, DeliveryStatus.UNAVAILABLE):
            item.status = NotificationStatus.PENDING
            item.scheduled_at = self._clock() + timedelta(seconds=result.retry_after_seconds)
            item.error = (
                "Telegram rate limit; retry scheduled."
                if result.status == DeliveryStatus.RATE_LIMITED
                else "Connection unavailable; retry scheduled."
            )
        elif result.status == DeliveryStatus.REJECTED:
            item.status = NotificationStatus.FAILED
            item.error = (
                "Telegram rejected the message. Check your bot token, chat ID and bot access."
            )
        else:
            item.status = NotificationStatus.UNCERTAIN
            item.error = (
                "Delivery could not be confirmed. Check Telegram before creating another reminder."
            )
        await self._repository.save(user_id, item)
        await self._unit_of_work.commit()
        return True
