"""Run the notification dispatcher independently of market sync jobs."""

import asyncio
import logging

from app.core.config import get_settings
from app.core.di import create_container
from app.domains.notifications.dispatch import NotificationDispatchService


async def run_dispatcher() -> None:
    # httpx INFO logs contain bot tokens in request paths.
    logging.getLogger("httpx").disabled = True
    logging.getLogger("httpcore").disabled = True
    logging.getLogger("httpcore").setLevel(logging.CRITICAL)
    settings = get_settings()
    async with create_container(settings) as container:
        while True:
            try:
                async with container() as scope:
                    service = await scope.get(NotificationDispatchService)
                    await service.dispatch_one()
            except Exception:
                # Deliberately omit exception text, request URLs and payloads.
                logging.getLogger(__name__).warning("Notification dispatch unavailable; retrying")
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(run_dispatcher())
