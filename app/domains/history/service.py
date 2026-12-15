from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from app.core.config import DEFAULT_REFRESH, RefreshPolicy
from app.core.freshness import get_refresh_deadline
from app.core.repository import UnitOfWork
from app.domains.history.gateway import HistoryGateway
from app.domains.history.models import (
    HistoryPublicationState,
    HistorySeries,
    HistoryState,
    LiquidityPage,
    LiquidityQuery,
)
from app.domains.history.repository import HistoryRepository
from app.domains.history.retention import get_retention_cutoff
from app.domains.market.models import HubId, get_hub


class HistoryService:
    def __init__(
        self,
        repository: HistoryRepository,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        refresh_policy: RefreshPolicy = DEFAULT_REFRESH,
    ) -> None:
        self._repository, self._clock = repository, clock
        self._refresh_policy = refresh_policy

    async def get_liquidity(self, query: LiquidityQuery) -> LiquidityPage:
        now = self._clock()
        items, total = await self._repository.get_liquidity(query, now)
        return LiquidityPage(
            hub=get_hub(query.hub_id),
            days=query.days,
            start_date=now.date() - timedelta(days=query.days),
            end_date=now.date() - timedelta(days=1),
            items=items,
            total=total,
            limit=query.limit,
            offset=query.offset,
        )

    async def get_history_series(self, hub_id: HubId, type_id: int, days: int) -> HistorySeries:
        hub, now = get_hub(hub_id), self._clock()
        state = await self._repository.get_state(hub.region_id, type_id)
        return HistorySeries(
            hub=hub,
            type_id=type_id,
            state=state,
            stale=state is None
            or get_refresh_deadline(state.synced_at, self._refresh_policy.history) <= now,
            days=await self._repository.get_history_series(
                hub.region_id,
                type_id,
                now.date() - timedelta(days=days),
                now.date() - timedelta(days=1),
            ),
        )


class HistorySyncService:
    def __init__(
        self,
        repository: HistoryRepository,
        gateway: HistoryGateway,
        unit_of_work: UnitOfWork,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        refresh_policy: RefreshPolicy = DEFAULT_REFRESH,
    ) -> None:
        self._refresh_policy = refresh_policy
        self._repository, self._gateway, self._unit_of_work, self._clock = (
            repository,
            gateway,
            unit_of_work,
            clock,
        )

    async def is_region_published(self, region_id: int) -> bool:
        now = self._clock()
        target = now.date() - timedelta(days=1)
        previous = await self._repository.get_publication_state(region_id)
        if previous is not None:
            if previous.target_date == target and previous.ready:
                return True
            if previous.next_check_at > now:
                return False
        probes = await self._repository.get_publication_probe_ids(region_id, now)
        if not probes:
            # Bootstrap a new region; future checks use its saved liquid history.
            return True
        ready = True
        next_check = now + timedelta(seconds=self._refresh_policy.history_publication_retry_seconds)
        for type_id in probes:
            downloaded = await self._gateway.fetch(region_id, type_id)
            ready = ready and any(day.date == target for day in downloaded.days)
            next_check = max(next_check, downloaded.expires_at)
        try:
            await self._repository.save_publication_state(
                HistoryPublicationState(
                    region_id=region_id,
                    target_date=target,
                    ready=ready,
                    next_check_at=next_check,
                )
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return ready

    async def sync_if_stale(self, region_id: int, type_id: int) -> bool:
        state = await self._repository.get_state(region_id, type_id)
        now = self._clock()
        if (
            state is not None
            and (
                state.next_check_at
                or max(
                    state.expires_at,
                    get_refresh_deadline(state.synced_at, self._refresh_policy.history),
                )
            )
            > now
        ):
            return False
        downloaded = await self._gateway.fetch(region_id, type_id)
        # Ignore incomplete current-day data; averages always use completed UTC days.
        cutoff = get_retention_cutoff(now, self._refresh_policy.history_retention_months)
        days = [day for day in downloaded.days if cutoff <= day.date < now.date()]
        target = now.date() - timedelta(days=1)
        retries = state.retry_count if state is not None and state.retry_date == target else 0
        recently_active = (
            sum(day.volume > 0 and day.date >= now.date() - timedelta(days=14) for day in days) >= 7
        )
        missing_yesterday = not any(day.date == target for day in days)
        next_check = max(downloaded.expires_at, now + self._refresh_policy.history)
        if (
            recently_active
            and missing_yesterday
            and retries < self._refresh_policy.history_missing_day_retries
        ):
            next_check = max(
                downloaded.expires_at,
                now + timedelta(seconds=self._refresh_policy.history_publication_retry_seconds),
            )
            retries += 1
        state = HistoryState(
            region_id=region_id,
            type_id=type_id,
            synced_at=self._clock(),
            expires_at=downloaded.expires_at,
            next_check_at=next_check,
            retry_date=target,
            retry_count=retries,
        )
        try:
            await self._repository.replace(state, days)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return True

    async def prune_before(self, cutoff: date) -> int:
        try:
            deleted = await self._repository.prune_before(cutoff)
            await self._unit_of_work.commit()
            return deleted
        except BaseException:
            await self._unit_of_work.rollback()
            raise
