from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.repository import SQLAlchemyUnitOfWork
from app.domains.history.gateway import HistoryGateway
from app.domains.history.models import HistoryDownload
from app.domains.history.repository import SQLHistoryRepository
from app.domains.history.service import HistorySyncService
from tests.domains.catalog.test_catalog import NOW
from tests.domains.history.test_history import REGION, FakeRepository, day, get_state
from tests.domains.history.test_history import session as session


async def test_publication_requires_all_probes_and_survives_service_restart() -> None:
    repository = FakeRepository()
    gateway = AsyncMock(spec=HistoryGateway)
    gateway.fetch.side_effect = [
        HistoryDownload(days=[day()], expires_at=NOW + timedelta(hours=2)),
        HistoryDownload(days=[day(2)], expires_at=NOW + timedelta(hours=2)),
        HistoryDownload(days=[day()], expires_at=NOW + timedelta(hours=2)),
    ]
    unit_of_work = AsyncMock(spec=SQLAlchemyUnitOfWork)
    service = HistorySyncService(repository, gateway, unit_of_work, lambda: NOW)
    assert not await service.is_region_published(REGION)
    assert repository.publication.next_check_at == NOW + timedelta(hours=2)
    restarted = HistorySyncService(
        repository, gateway, unit_of_work, lambda: NOW + timedelta(hours=1)
    )
    assert not await restarted.is_region_published(REGION)
    assert gateway.fetch.await_count == 3
    gateway.fetch.side_effect = None
    gateway.fetch.return_value = HistoryDownload(days=[day()], expires_at=NOW + timedelta(hours=3))
    service = HistorySyncService(
        repository, gateway, unit_of_work, lambda: NOW + timedelta(hours=2)
    )
    assert await service.is_region_published(REGION)
    assert await service.is_region_published(REGION)
    assert gateway.fetch.await_count == 6


async def test_liquid_missing_day_has_bounded_retries_but_quiet_items_do_not() -> None:
    repository = FakeRepository()
    gateway = AsyncMock(spec=HistoryGateway)
    unit_of_work = AsyncMock(spec=SQLAlchemyUnitOfWork)
    clock = [NOW]

    async def download(region_id: int, type_id: int) -> HistoryDownload:
        return HistoryDownload(days=[day(i) for i in range(2, 12)], expires_at=clock[0])

    gateway.fetch.side_effect = download
    service = HistorySyncService(repository, gateway, unit_of_work, lambda: clock[0])
    for attempt in range(4):
        assert await service.sync_if_stale(REGION, 10)
        assert repository.current is not None
        interval = timedelta(hours=1 if attempt < 3 else 24)
        assert repository.current.next_check_at == clock[0] + interval
        assert not await service.sync_if_stale(REGION, 10)
        clock[0] += interval
    assert repository.current is not None
    assert repository.current.retry_count == 3
    repository.current = None
    gateway.fetch.side_effect = None
    gateway.fetch.return_value = HistoryDownload(days=[day(4)], expires_at=clock[0])
    assert await service.sync_if_stale(REGION, 10)
    assert repository.current is not None
    assert repository.current.next_check_at == clock[0] + timedelta(days=1)


async def test_sql_publication_state_and_retry_deadlines(session: AsyncSession) -> None:
    repository = SQLHistoryRepository(session)
    fake = FakeRepository()
    gateway = AsyncMock(spec=HistoryGateway)
    gateway.fetch.return_value = HistoryDownload(days=[day()], expires_at=NOW)
    service = HistorySyncService(fake, gateway, SQLAlchemyUnitOfWork(session), lambda: NOW)
    assert await service.is_region_published(REGION)
    assert await repository.get_publication_state(REGION) is None
    await repository.save_publication_state(fake.publication)
    await session.commit()
    assert await repository.get_publication_state(REGION) == fake.publication
    state = get_state().model_copy(update={"next_check_at": NOW + timedelta(hours=1)})
    await repository.replace(state, [day(i) for i in range(1, 10)])
    assert await repository.get_publication_probe_ids(REGION, NOW) == [10]
    assert await repository.find_due_type_ids(REGION, [10], NOW) == set()
    # Retry overrides the normal 24-hour age, but still honors next_check_at.
    assert await repository.find_due_type_ids(REGION, [10], NOW + timedelta(hours=1)) == {10}


async def test_failed_publication_save_rolls_back() -> None:
    repository = FakeRepository()
    repository.save_publication_state = AsyncMock(side_effect=RuntimeError("failure"))  # type: ignore[method-assign]
    gateway = AsyncMock(spec=HistoryGateway)
    gateway.fetch.return_value = HistoryDownload(days=[day()], expires_at=NOW)
    unit_of_work = AsyncMock(spec=SQLAlchemyUnitOfWork)
    service = HistorySyncService(repository, gateway, unit_of_work, lambda: NOW)
    with pytest.raises(RuntimeError):
        await service.is_region_published(REGION)
    unit_of_work.rollback.assert_awaited_once()
