from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.catalog.repository import SQLItemTypeRepository
from app.domains.history.repository import SQLHistoryRepository
from app.domains.invention.repository import InventionRepository
from app.domains.manufacturing.calculation import calculate
from app.domains.manufacturing.demand import estimate_buy_demand
from app.domains.manufacturing.models import ManufacturingQuery
from app.domains.manufacturing.service import ManufacturingService
from app.domains.manufacturing.timing import calculate_timing
from tests.domains.catalog.test_catalog import NOW, item
from tests.domains.history.test_history import day, get_state
from tests.domains.invention.test_invention import get_plan, request
from tests.domains.manufacturing.test_manufacturing import calculation_input, seed
from tests.domains.manufacturing.test_manufacturing import session as session


@pytest.mark.parametrize("lines", [1, 10])
async def test_daily_capacity_compares_selected_lines_with_completed_day_regional_volume(
    session: AsyncSession, lines: int
) -> None:
    repository = await seed(session)
    service = ManufacturingService(repository, SQLHistoryRepository(session), lambda: NOW)
    result = await service.get_opportunities(
        ManufacturingQuery(type_ids=[10], production_lines=lines)
    )
    item = result.items[0]
    assert item.daily_production_units == 48 * lines
    assert item.daily_units is not None
    assert item.daily_volume_share_pct is not None
    assert abs(item.daily_volume_share_pct - Decimal(7200 * lines)) < Decimal(".001")
    assert item.daily_volume_share_pct > 100
    missing = await service.get_opportunities(ManufacturingQuery(type_ids=[20]))
    assert missing.items[0].daily_volume_share_pct is None
    await SQLHistoryRepository(session).replace(get_state(), [day(volume=0)])
    empty = await service.get_opportunities(ManufacturingQuery(type_ids=[10]))
    assert empty.items[0].daily_volume_share_pct is None


@pytest.mark.parametrize("flag", ["include_invention_time", "include_copying_time"])
def test_capacity_uses_enabled_preparation_and_is_independent_of_money(flag: str) -> None:
    query = ManufacturingQuery.model_validate({"production_lines": 10, flag: True})
    data = calculation_input()
    result = calculate(data, query)
    assert result is not None
    for profit in (Decimal(0), Decimal(-10)):
        calculated = result.model_copy(
            update={"profit_per_unit": profit, "profit_per_day": profit * 480}
        )
        timing = calculate_timing(
            data.product_quote, calculated, None, query, get_plan(), Decimal(3600)
        )
        assert timing.daily_production_units == 160
    faster = query.model_copy(update={"invention_slots": 10})
    timing = calculate_timing(data.product_quote, result, None, faster, get_plan(), Decimal(3600))
    assert timing.daily_production_units == 400


def test_ammo_output_quantity_and_buy_demand_do_not_cap_capacity() -> None:
    query = ManufacturingQuery(production_lines=10, product_order_type="buy")
    data = calculation_input()
    data.recipe.units = 5000
    result = calculate(data, query)
    assert result is not None
    demand = estimate_buy_demand(data.product_quote, result, query)
    assert demand.full_runs == 0
    timing = calculate_timing(data.product_quote, result, demand, query, None, Decimal(0))
    assert timing.daily_production_units == 1200000


async def test_optional_daily_volume_share_limit_keeps_boundary_and_excludes_unknown(
    session: AsyncSession,
) -> None:
    repository = await seed(session)
    service = ManufacturingService(repository, SQLHistoryRepository(session), lambda: NOW)
    query = ManufacturingQuery(type_ids=[10, 20])
    page = await service.get_opportunities(query)
    assert len(page.items) == 2
    share = next(item.daily_volume_share_pct for item in page.items if item.type_id == 10)
    assert share is not None
    boundary = await service.get_opportunities(
        query.model_copy(update={"max_daily_volume_share_pct": share})
    )
    assert [item.type_id for item in boundary.items] == [10]
    hidden = await service.get_opportunities(
        query.model_copy(update={"max_daily_volume_share_pct": share - 1})
    )
    assert hidden.total == 0
    assert ManufacturingQuery().max_daily_volume_share_pct is None


@pytest.mark.parametrize("lines", [1, 10])
async def test_restart_schedule_reduces_daily_profit_and_capacity(
    session: AsyncSession, lines: int
) -> None:
    repository = await seed(session)
    await SQLItemTypeRepository(session).upsert_many([item(10, meta_group_id=1)])
    service = ManufacturingService(repository, SQLHistoryRepository(session), lambda: NOW)
    query = ManufacturingQuery(type_ids=[10], production_lines=lines)
    continuous = (await service.get_opportunities(query)).items[0]
    scheduled = (
        await service.get_opportunities(
            query.model_copy(
                update={
                    "account_restart_downtime": True,
                    "availability_windows": "09:00-21:00",
                }
            )
        )
    ).items[0]
    assert continuous.schedule_efficiency_pct is None
    assert scheduled.schedule_efficiency_pct == 50
    assert scheduled.continuous_profit_per_day == continuous.rank_profit_per_day
    assert continuous.rank_profit_per_day is not None
    assert scheduled.rank_profit_per_day == continuous.rank_profit_per_day / 2
    assert continuous.daily_production_units is not None
    assert scheduled.daily_production_units == continuous.daily_production_units / 2
    assert scheduled.daily_volume_share_pct is not None
    assert continuous.daily_volume_share_pct is not None
    assert scheduled.daily_volume_share_pct == continuous.daily_volume_share_pct / 2


@pytest.mark.parametrize("lines", [1, 10])
async def test_t2_schedule_uses_all_copy_runs_per_line(session: AsyncSession, lines: int) -> None:
    repository = await seed(session)
    invention = AsyncMock(spec=InventionRepository)
    cached = request()
    invention.get_requests.return_value = {cached.key: cached}
    service = ManufacturingService(
        repository, SQLHistoryRepository(session), lambda: NOW, invention=invention
    )
    result = await service.get_opportunities(
        ManufacturingQuery(
            type_ids=[10],
            production_lines=lines,
            account_restart_downtime=True,
            availability_windows="09:00-23:00",
        )
    )
    # Ten one-hour runs per BPC: two ten-hour jobs in every 24-hour cycle.
    candidate = result.items[0]
    assert candidate.bpc_manufacturing_runs == 10
    assert candidate.schedule_efficiency_pct is not None
    assert abs(candidate.schedule_efficiency_pct - Decimal(2000) / 24) < Decimal(".00001")
    assert candidate.continuous_profit_per_day is not None
    assert candidate.rank_profit_per_day is not None
    assert candidate.rank_profit_per_day < candidate.continuous_profit_per_day
