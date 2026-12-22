from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.history.repository import SQLHistoryRepository
from app.domains.manufacturing.models import ManufacturingQuery
from app.domains.manufacturing.procurement import price_material_batch
from app.domains.manufacturing.service import ManufacturingService
from app.domains.market.repository import SQLMarketRepository
from tests.domains.catalog.test_catalog import NOW
from tests.domains.manufacturing.test_manufacturing import recipe, seed
from tests.domains.manufacturing.test_manufacturing import session as session
from tests.domains.market.test_market import get_state, price


def test_weighted_material_price_and_whole_run_stock_limit() -> None:
    quote = price(
        34,
        sell_price="3",
        sell_levels=[
            {"price": "3.3", "volume": 10},
            {"price": "3", "volume": 10},
            {"price": "100", "volume": 1000},
        ],
    )
    runs, priced = price_material_batch(recipe(), {34: quote}, 5, Decimal(10))
    assert runs == 2
    assert priced[34].sell_price == Decimal("3.15")
    assert quote.sell_price == 3
    assert price_material_batch(recipe(), {34: quote}, 5, Decimal(0))[0] == 1
    assert price_material_batch(recipe(), {34: price(34)}, 5, Decimal(5)) == (0, {})


@pytest.mark.parametrize(("tolerance", "units", "cost"), [(0, 4, "15"), (10, 20, "16.2")])
async def test_opportunities_use_material_depth_for_demand_and_profit(
    session: AsyncSession, tolerance: int, units: int, cost: str
) -> None:
    repository = await seed(session)
    await SQLMarketRepository(session).replace(
        get_state(),
        [
            price(
                10,
                buy_price="25",
                sell_price="30",
                buy_volume=20,
                buy_levels=[{"price": "25", "volume": 2}, {"price": "24", "volume": 18}],
            ),
            price(
                34,
                sell_price="3",
                sell_levels=[
                    {"price": "3", "volume": 20},
                    {"price": "3.3", "volume": 80},
                ],
            ),
        ],
    )
    service = ManufacturingService(repository, SQLHistoryRepository(session), lambda: NOW)
    query = ManufacturingQuery(
        type_ids=[10], product_order_type="buy", material_purchase_tolerance_pct=tolerance
    )
    result = (await service.get_opportunities(query)).items[0]
    assert result.production_limit_units == units
    assert result.material_cost_per_unit == Decimal(cost)
    assert (
        result.profit_at_current_buy_price == (50 + 24 * (units - 2)) - (Decimal(cost) + 2) * units
    )
    assert result.profit_per_unit * units == result.profit_at_current_buy_price
    assert result.rank_profit_per_day == result.profit_at_current_buy_price
    assert result.margin_pct == result.profit_per_unit / result.total_cost_per_unit * 100
    assert ("material_purchase_limited" in result.demand_warnings) == (units < 20)
    assert (
        ManufacturingQuery(material_purchase_tolerance_pct="").material_purchase_tolerance_pct
        is None
    )
