import asyncio
from unittest.mock import AsyncMock

import pytest

from app.domains.trading.limiter import TradingCalculationLimiter
from app.domains.trading.models import TradingPage


async def test_limiter_bounds_work_and_releases_slots_after_error_and_cancellation() -> None:
    limiter = TradingCalculationLimiter(1)
    started = asyncio.Event()
    release = asyncio.Event()
    result = AsyncMock(spec=TradingPage)

    async def blocked() -> TradingPage:
        started.set()
        await release.wait()
        return result

    first = asyncio.create_task(limiter.run(blocked))
    await started.wait()
    second_work = AsyncMock(return_value=result)
    second = asyncio.create_task(limiter.run(second_work))
    await asyncio.sleep(0)
    second_work.assert_not_awaited()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert await asyncio.wait_for(second, 1) is result

    async def fail() -> TradingPage:
        raise ValueError("failed")

    with pytest.raises(ValueError, match="failed"):
        await limiter.run(fail)
    assert await asyncio.wait_for(limiter.run(second_work), 1) is result


def test_limiter_rejects_zero_capacity() -> None:
    with pytest.raises(ValueError, match="positive"):
        TradingCalculationLimiter(0)
