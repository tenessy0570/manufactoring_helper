from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr


class NotificationStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    FAILED = "failed"
    UNCERTAIN = "uncertain"
    CANCELLED = "cancelled"


class DelayUnit(StrEnum):
    MINUTES = "minutes"
    HOURS = "hours"


class TelegramSettingsInput(BaseModel):
    chat_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    bot_token: SecretStr | None = Field(default=None, min_length=20, max_length=200)


class TelegramSettingsView(BaseModel):
    chat_id: str | None = None
    token_saved: bool = False


class NotificationInput(BaseModel):
    text: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    delay: int = Field(ge=1, le=525600)
    unit: DelayUnit = DelayUnit.MINUTES


class Notification(BaseModel):
    id: UUID
    text: str
    scheduled_at: datetime
    status: NotificationStatus
    created_at: datetime
    last_attempt_at: datetime | None = None
    sent_at: datetime | None = None
    error: str | None = None


class DeliveryStatus(StrEnum):
    SENT = "sent"
    RATE_LIMITED = "rate_limited"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"
    UNCERTAIN = "uncertain"


class DeliveryResult(BaseModel):
    status: DeliveryStatus
    retry_after_seconds: int = 60
