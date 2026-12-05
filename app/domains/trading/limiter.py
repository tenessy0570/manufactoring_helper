import asyncio
from collections.abc import Awaitable, Callable

from app.domains.trading.models import TradingPage


class TradingCalculationLimiter:
    """Bound active calculations per API process; waiting requests do not occupy DB connections."""

    def __init__(self, max_concurrency: int) -> None:
        if max_concurrency < 1:
            raise ValueError("Trading concurrency must be positive")
        self._slots = asyncio.Semaphore(max_concurrency)

    async def run(self, calculate: Callable[[], Awaitable[TradingPage]]) -> TradingPage:
        async with self._slots:
            return await calculate()
