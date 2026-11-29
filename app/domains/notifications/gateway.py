from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.domains.notifications.models import DeliveryResult, DeliveryStatus


class TelegramGateway(ABC):
    @abstractmethod
    async def send_message(self, token: str, chat_id: str, text: str) -> DeliveryResult: ...


class HttpTelegramGateway(TelegramGateway):
    async def send_message(self, token: str, chat_id: str, text: str) -> DeliveryResult:
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                response = await client.post(
                    "https://api.telegram.org/bot" + token + "/sendMessage",
                    json={"chat_id": chat_id, "text": text},
                )
            payload: Any = response.json()
            if response.is_success and isinstance(payload, dict) and payload.get("ok") is True:
                return DeliveryResult(status=DeliveryStatus.SENT)
            if response.status_code == 429:
                parameters = payload.get("parameters", {}) if isinstance(payload, dict) else {}
                retry = parameters.get("retry_after", 60) if isinstance(parameters, dict) else 60
                retry = retry if isinstance(retry, int) else 60
                return DeliveryResult(
                    status=DeliveryStatus.RATE_LIMITED,
                    retry_after_seconds=max(1, min(retry, 86400)),
                )
            return DeliveryResult(status=DeliveryStatus.REJECTED)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return DeliveryResult(status=DeliveryStatus.UNAVAILABLE)
        except Exception:
            # No raw Telegram errors or request URLs cross the adapter boundary.
            return DeliveryResult(status=DeliveryStatus.UNCERTAIN)
