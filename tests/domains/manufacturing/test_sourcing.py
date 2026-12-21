from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.catalog.repository import ItemTypeRepository
from app.domains.history.repository import SQLHistoryRepository
from app.domains.invention.repository import InventionRepository
from app.domains.manufacturing.models import CalculatorQuery, MaterialSource, RecipeState
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.manufacturing.service import ManufacturingService
from app.domains.manufacturing.sourcing import MaterialSourcingService
from app.domains.market.models import MarketPrice
from tests.domains.catalog.test_catalog import NOW
from tests.domains.manufacturing.test_manufacturing import recipe, recipe_state, seed
from tests.domains.manufacturing.test_manufacturing import session as session
from tests.domains.market.test_market import price


def make_planner(
    *, expensive: bool = False, cycle: bool = False, max_depth: int = 8
) -> MaterialSourcingService:
    repository = AsyncMock(spec=ManufacturingRepository)
    states = {
        10: recipe_state(recipe=recipe(materials=[{"type_id": 20, "quantity": 3}])),
        20: recipe_state(
            20,
            recipe=recipe(
                type_id=20, units=2, job_cost=2, materials=[{"type_id": 30, "quantity": 4}]
            ),
        ),
        30: recipe_state(
            30,
            recipe=recipe(
                type_id=30,
                units=5,
                job_cost=1,
                materials=[{"type_id": 20 if cycle else 40, "quantity": 2}],
            ),
        ),
        40: recipe_state(40, recipe=None),
    }

    async def get_recipes(ids: list[int]) -> dict[int, RecipeState]:
        return {type_id: states[type_id] for type_id in ids if type_id in states}

    async def get_quotes(hub: str, ids: list[int]) -> dict[int, MarketPrice]:
        prices = {20: 100, 30: 50, 40: 1000 if expensive else 1}
        return {
            type_id: price(type_id, sell_price=str(prices[type_id]), buy_price=str(prices[type_id]))
            for type_id in ids
        }

    repository.get_recipes.side_effect = get_recipes
    repository.get_quotes.side_effect = get_quotes
    return MaterialSourcingService(
        repository,
        AsyncMock(spec=ItemTypeRepository),
        AsyncMock(spec=InventionRepository),
        AsyncMock(),
        max_depth=max_depth,
    )


async def test_recursive_whole_runs_include_installation_and_excess_units() -> None:
    result = await make_planner().plan(10, CalculatorQuery())
    assert result is not None
    component = result.materials[0]
    assert component.source == MaterialSource.BUILD
    assert component.manufacturing_runs == 2
    assert component.produced_units == 4
    assert component.quantity == 3
    assert component.children[0].source == MaterialSource.BUILD
    assert component.children[0].manufacturing_runs == 2
    # 4 raw units + 2*1 intermediate jobs + 2*2 component jobs.
    assert result.material_cost == 10
    assert result.market_cost == 300
    assert result.savings == 290
    assert result.materials[0].manufacturing_seconds > 0


async def test_expensive_recursive_branch_is_bought_instead() -> None:
    result = await make_planner(expensive=True).plan(10, CalculatorQuery())
    assert result is not None
    assert result.materials[0].source == MaterialSource.BUY
    assert result.material_cost == 300
    assert result.savings == 0


async def test_broker_only_on_actual_purchases_and_taxes_on_every_build() -> None:
    result = await make_planner().plan(
        10,
        CalculatorQuery(
            material_order_type="buy",
            buy_broker_fee=Decimal(10),
            facility_tax=Decimal(1),
            system_cost_index=Decimal(1),
        ),
    )
    assert result is not None
    assert result.broker_fee == Decimal("0.4")
    assert result.material_cost == 18
    assert result.savings == Decimal("311.6")


@pytest.mark.parametrize("options", [{"cycle": True}, {"max_depth": 1}])
async def test_limits_terminate_recursive_exploration(options: dict[str, bool | int]) -> None:
    planner = make_planner(
        cycle=bool(options.get("cycle", False)), max_depth=int(options.get("max_depth", 8))
    )
    result = await planner.plan(10, CalculatorQuery())
    assert result is not None
    assert not result.complete
    assert result.warnings


async def test_calculator_profit_uses_sourcing_only_when_enabled(session: AsyncSession) -> None:
    repository = await seed(session)
    result = await make_planner().plan(10, CalculatorQuery())
    assert result is not None
    result.materials[0].type_id = 34
    sourcing = AsyncMock(spec=MaterialSourcingService)
    sourcing.plan.return_value = result
    service = ManufacturingService(
        repository, SQLHistoryRepository(session), lambda: NOW, sourcing=sourcing
    )
    normal = await service.get_calculator_page(10, CalculatorQuery())
    changed = await service.get_calculator_page(
        10, CalculatorQuery(build_materials_if_cheaper=True)
    )
    assert normal.batch is not None
    assert changed.batch is not None
    assert normal.batch.sourcing_plan is None
    assert changed.batch.sourcing_plan is not None
    assert changed.batch.total_cost == 14
    assert changed.batch.profit == 46
    assert changed.batch.margin_pct == Decimal(46) / 14 * 100
    assert changed.batch.duration_seconds > normal.batch.duration_seconds
    assert changed.batch.profit_per_day != normal.batch.profit_per_day


async def test_missing_nested_prices_falls_back_to_component_purchase() -> None:
    planner = make_planner()
    get_quotes = planner._repository.get_quotes
    assert isinstance(get_quotes, AsyncMock)
    original = get_quotes.side_effect

    async def missing_raw(hub: str, ids: list[int]) -> dict[int, MarketPrice]:
        return {} if ids == [40] else await original(hub, ids)

    get_quotes.side_effect = missing_raw
    result = await planner.plan(10, CalculatorQuery())
    assert result is not None
    assert not result.complete
    assert result.material_cost > 0
    assert result.materials[0].source == MaterialSource.BUY


async def test_unavailable_invention_cost_does_not_make_build_free() -> None:
    planner = make_planner()
    get_item = planner._catalog.get
    assert isinstance(get_item, AsyncMock)
    get_item.return_value = None
    result = await planner.plan(10, CalculatorQuery(include_invention_cost=True))
    assert result is not None
    assert not result.complete
    assert result.materials[0].source == MaterialSource.BUY
    assert result.material_cost == 300


async def test_missing_comparison_retains_market_costs_with_warning(session: AsyncSession) -> None:
    repository = await seed(session)
    sourcing = AsyncMock(spec=MaterialSourcingService)
    sourcing.plan.return_value = None
    service = ManufacturingService(
        repository, SQLHistoryRepository(session), lambda: NOW, sourcing=sourcing
    )
    result = await service.get_calculator_page(10, CalculatorQuery(build_materials_if_cheaper=True))
    assert result.sourcing_warning
    assert result.batch is not None
    assert result.batch.sourcing_plan is None
    assert result.batch.total_cost > 0


async def test_uncatalogued_standard_components_can_be_built_with_invention_enabled() -> None:
    planner = make_planner()
    get_item = planner._catalog.get
    assert isinstance(get_item, AsyncMock)
    get_item.return_value = None
    lookup = AsyncMock(return_value=1)
    planner._resolve_meta_group = lookup
    result = await planner.plan(10, CalculatorQuery(include_invention_cost=True))
    assert result is not None
    assert result.material_cost == 10
    assert result.complete
    assert result.materials[0].source == MaterialSource.BUILD
    assert lookup.await_count == 2
    assert not any("Unknown component" in warning for warning in result.warnings)


async def test_calculator_daily_profit_scales_with_production_lines(session: AsyncSession) -> None:
    repository = await seed(session)
    service = ManufacturingService(repository, SQLHistoryRepository(session), lambda: NOW)
    single = await service.get_calculator_page(10, CalculatorQuery(manufacturing_runs=4))
    double = await service.get_calculator_page(
        10, CalculatorQuery(manufacturing_runs=4, production_lines=2)
    )
    assert single.batch is not None
    assert double.batch is not None
    assert double.batch.duration_seconds * 2 == single.batch.duration_seconds
    assert single.batch.profit_per_day is not None
    assert double.batch.profit_per_day == single.batch.profit_per_day * 2
