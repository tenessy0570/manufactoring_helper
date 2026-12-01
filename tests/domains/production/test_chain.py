from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from dishka import Provider, Scope, make_async_container

from app.domains.accounts.models import Credentials
from app.domains.accounts.service import AccountService
from app.domains.catalog.models import ItemNamesResult
from app.domains.catalog.names import ItemNameService
from app.domains.catalog.technology import ComponentTechnologyService
from app.domains.invention.shopping import ShoppingService
from app.domains.manufacturing.models import (
    CalculatorQuery,
    MaterialSource,
    SourcingDecision,
    SourcingPlan,
)
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.manufacturing.service import ManufacturingService, ManufacturingSyncService
from app.domains.production.chain import ProductionChainService
from app.domains.production.errors import ProductionError
from app.domains.production.models import (
    CalculatorProductionInput,
    EntryInput,
    EstimateInput,
    PurchaseListInput,
    StageCreate,
    StageDetails,
)
from app.domains.production.service import ProductionEstimateService, ProductionService
from app.main import create_app
from tests.domains.accounts.test_accounts import make_user
from tests.domains.manufacturing.test_manufacturing import recipe, recipe_state
from tests.domains.market.test_market import price
from tests.domains.production.test_production import service
from tests.domains.production.test_production import sql_services as sql_services
from tests.helpers import make_settings


def make_chain(productions: ProductionService | None = None) -> ProductionChainService:
    raw = SourcingDecision(type_id=40, quantity=4, source=MaterialSource.BUY, cost=Decimal(4))
    intermediate = SourcingDecision(
        type_id=30,
        quantity=8,
        source=MaterialSource.BUILD,
        cost=Decimal(6),
        manufacturing_runs=2,
        produced_units=10,
        job_cost=Decimal(2),
        children=[raw],
    )
    component = SourcingDecision(
        type_id=20,
        quantity=3,
        source=MaterialSource.BUILD,
        cost=Decimal(10),
        manufacturing_runs=2,
        produced_units=4,
        job_cost=Decimal(4),
        children=[intermediate],
    )
    plan = SourcingPlan(
        materials=[
            component,
            SourcingDecision(type_id=50, quantity=2, source=MaterialSource.BUY, cost=Decimal(6)),
        ],
        material_cost=Decimal(16),
        broker_fee=Decimal(0),
        market_cost=Decimal(300),
        savings=Decimal(284),
    )
    calculator = AsyncMock(spec=ManufacturingService)
    calculator.get_calculator_page.return_value = SimpleNamespace(
        batch=SimpleNamespace(
            sourcing_plan=plan, runs=1, units=1, job_cost=Decimal(4), invention_cost=Decimal(5)
        ),
        items=[object()],
    )
    names = AsyncMock(spec=ItemNameService)
    names.resolve.return_value = ItemNamesResult(
        names={10: "Ship", 20: "Component", 30: "Intermediate", 40: "Raw", 50: "Other"},
        missing_type_ids=[],
    )
    market = AsyncMock(spec=ManufacturingRepository)
    states = {
        10: recipe_state(
            recipe=recipe(
                materials=[{"type_id": 20, "quantity": 3}, {"type_id": 50, "quantity": 2}]
            )
        ),
        20: recipe_state(
            20,
            recipe=recipe(
                type_id=20, units=2, job_cost=2, materials=[{"type_id": 30, "quantity": 4}]
            ),
        ),
        30: recipe_state(
            30,
            recipe=recipe(
                type_id=30, units=5, job_cost=1, materials=[{"type_id": 40, "quantity": 2}]
            ),
        ),
    }
    market.get_recipes.side_effect = lambda ids: {i: states[i] for i in ids if i in states}
    market.get_quotes.return_value = {40: price(40, sell_price="1"), 50: price(50, sell_price="3")}
    technology = AsyncMock(spec=ComponentTechnologyService)
    technology.get_meta_group_id.return_value = 1
    return ProductionChainService(
        productions or service(),
        calculator,
        market,
        AsyncMock(spec=ManufacturingSyncService),
        names,
        technology,
    )


async def test_import_snapshots_do_not_record_expenses_and_preserve_integer_runs() -> None:
    chain = make_chain()
    user = uuid4()
    row = await chain.create_from_calculator(
        user, CalculatorProductionInput(type_id=10, settings=CalculatorQuery())
    )
    assert row.user_id == user
    assert row.totals["cost"] == 0
    assert row.entries == []
    root, component, intermediate = row.stages
    assert root.materials[0].supplied_by == component.id
    assert component.materials[0].supplied_by == intermediate.id
    assert intermediate.manufacturing_runs == 2
    assert intermediate.units_per_run == 5
    assert intermediate.required_units == 8
    estimated_total = Decimal(0)
    for stage in row.stages:
        assert stage.estimated_materials is not None
        assert stage.estimated_manufacturing is not None
        assert stage.estimated_invention is not None
        estimated_total += (
            stage.estimated_materials + stage.estimated_manufacturing + stage.estimated_invention
        )
    assert estimated_total == 25
    for stage in row.stages:
        for kind in ("materials", "manufacturing", "invention"):
            row = await chain._productions.save_entry(
                user,
                row.id,
                EntryInput(
                    kind=kind,
                    amount=getattr(stage, "estimated_" + kind),
                    stage_id=stage.id,
                ),
            )
    assert row.totals["cost"] == 25  # no component market prices or transfer costs added
    with pytest.raises(ProductionError):
        await chain._productions.save_entry(
            uuid4(), row.id, EntryInput(kind="materials", amount=Decimal(1), stage_id=root.id)
        )
    with pytest.raises(ProductionError):
        await chain._productions.save_entry(
            user, row.id, EntryInput(kind="materials", amount=Decimal(1), stage_id=uuid4())
        )
    with pytest.raises(ProductionError):
        await chain._productions.save_entry(
            user, row.id, EntryInput(kind="income", amount=Decimal(1), stage_id=root.id)
        )


async def test_stage_estimates_and_multibuy_exclude_internally_built_inputs() -> None:
    chain = make_chain()
    row = await chain.create_from_calculator(
        uuid4(), CalculatorProductionInput(type_id=10, settings=CalculatorQuery())
    )
    estimator = ProductionEstimateService(
        chain._productions, chain._recipes, AsyncMock(spec=ShoppingService)
    )
    root, component, intermediate = row.stages
    for stage, expected in [(root, 6), (component, 0), (intermediate, 4)]:
        estimate = await estimator.estimate_cost(
            row.user_id,
            row.id,
            EstimateInput(
                kind="materials", stage_id=stage.id, manufacturing_runs=stage.manufacturing_runs
            ),
        )
        assert estimate.amount == expected
    purchases = await estimator.get_purchase_list(
        row.user_id,
        row.id,
        PurchaseListInput(kind="materials", stage_id=root.id, manufacturing_runs=1),
    )
    assert [(m.type_id, m.quantity) for m in purchases.materials] == [(50, 2)]
    purchases = await estimator.get_purchase_list(
        row.user_id,
        row.id,
        PurchaseListInput(kind="materials", stage_id=component.id, manufacturing_runs=2),
    )
    assert purchases.materials == []
    # Legacy no-stage API must also exclude linked inputs from final assembly.
    estimate = await estimator.estimate_cost(
        row.user_id, row.id, EstimateInput(kind="materials", manufacturing_runs=1)
    )
    assert estimate.amount == 6


async def test_stage_edit_buy_instead_and_restore_build_keep_existing_costs() -> None:
    chain = make_chain()
    row = await chain.create_from_calculator(
        uuid4(), CalculatorProductionInput(type_id=10, settings=CalculatorQuery())
    )
    root, component, intermediate = row.stages
    row = await chain.update_stage(row.user_id, row.id, root.id, StageDetails(manufacturing_runs=3))
    assert row.stages[1].required_units == 9
    assert row.stages[0].estimated_materials is None
    assert row.stages[1].manufacturing_runs == 2  # don't invent extra actual jobs
    row = await chain._productions.save_entry(
        row.user_id,
        row.id,
        EntryInput(kind="manufacturing", amount=Decimal(4), stage_id=intermediate.id),
    )
    with pytest.raises(ProductionError):
        await chain.delete_stage(row.user_id, row.id, component.id)
    row = await chain._productions.save_entry(
        row.user_id, row.id, EntryInput(kind="manufacturing", amount=Decimal(4)), row.entries[0].id
    )
    row = await chain.delete_stage(row.user_id, row.id, component.id)
    assert len(row.stages) == 1
    assert row.stages[0].materials[0].supplied_by is None
    assert row.totals["cost"] == 4
    row = await chain.add_stage(
        row.user_id, row.id, StageCreate(parent_id=root.id, type_id=20, manufacturing_runs=5)
    )
    assert len(row.stages) == 2
    assert row.stages[0].materials[0].supplied_by == row.stages[-1].id
    with pytest.raises(ProductionError):
        await chain.delete_stage(row.user_id, row.id, root.id)
    with pytest.raises(ProductionError):
        await chain.update_stage(uuid4(), row.id, root.id, StageDetails(manufacturing_runs=1))


async def test_missing_calculation_creates_no_partial_history_record() -> None:
    chain = make_chain()
    get_calculator_page = chain._calculator.get_calculator_page
    assert isinstance(get_calculator_page, AsyncMock)
    get_calculator_page.return_value = SimpleNamespace(batch=None)
    user = uuid4()
    with pytest.raises(ProductionError):
        await chain.create_from_calculator(
            user, CalculatorProductionInput(type_id=10, settings=CalculatorQuery())
        )
    assert await chain._productions.find(user) == []


async def test_chain_api_sql_roundtrip_and_account_isolation(
    sql_services: tuple[ProductionService, AccountService],
) -> None:
    productions, accounts = sql_services
    user = await make_user(accounts, "chain-owner", False)
    other = await make_user(accounts, "chain-other", False)
    chain = make_chain(productions)
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(lambda: productions, provides=ProductionService)
    provider.provide(lambda: accounts, provides=AccountService)
    provider.provide(lambda: chain, provides=ProductionChainService)
    container = make_async_container(provider)
    _, token = await accounts.login(
        Credentials(username="chain-owner", password="test-password-for-tests"), "test"
    )
    _, other_token = await accounts.login(
        Credentials(username="chain-other", password="test-password-for-tests"), "test"
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(create_app(container, make_settings())),
            base_url="http://test",
        ) as client:
            headers = {"X-Requested-With": "XMLHttpRequest"}
            client.cookies.set("eve_session", token)
            response = await client.post(
                "/api/v1/productions/from-calculator",
                json={"type_id": 10, "settings": {}},
                headers=headers,
            )
            assert response.status_code == 201, response.text
            row = response.json()
            path = "/api/v1/productions/" + row["id"]
            assert len(row["stages"]) == 3
            assert row["user_id"] == str(user.id)
            assert (await client.get(path)).json()["stages"] == row["stages"]
            stage_id = row["stages"][1]["id"]
            response = await client.put(
                path + "/stages/" + stage_id,
                json={"manufacturing_runs": 3, "actual_units": 5},
                headers=headers,
            )
            assert response.status_code == 200
            assert response.json()["stages"][1]["actual_units"] == 5
            response = await client.post(
                path + "/entries",
                json={"kind": "materials", "amount": "10.25", "stage_id": stage_id},
                headers=headers,
            )
            assert response.status_code == 201
            assert response.json()["totals"]["cost"] == "10.25"
            source_path = path + "/stages/" + stage_id + "/source"
            response = await client.put(source_path, json={"source": "buy"}, headers=headers)
            assert response.status_code == 200
            assert response.json()["stages"][0]["materials"][0]["buy_instead"]
            assert len(response.json()["stages"]) == 3
            assert response.json()["totals"]["cost"] == "10.25"
            response = await client.put(source_path, json={"source": "build"}, headers=headers)
            assert response.status_code == 200
            assert not response.json()["stages"][0]["materials"][0]["buy_instead"]
            assert (
                await client.put(source_path, json={"source": "invalid"}, headers=headers)
            ).status_code == 422
            client.cookies.set("eve_session", other_token)
            assert (
                await client.put(source_path, json={"source": "buy"}, headers=headers)
            ).status_code == 404
            assert other.id != user.id
            assert (await client.get(path)).status_code == 404
            response = await client.put(
                path + "/stages/" + stage_id, json={"manufacturing_runs": 1}, headers=headers
            )
            assert response.status_code == 404
            assert (
                await client.delete(path + "/stages/" + stage_id, headers=headers)
            ).status_code == 404
    finally:
        await container.close()


async def test_shortfall_purchases_only_difference_and_uses_actual_component_output() -> None:
    chain = make_chain()
    row = await chain.create_from_calculator(
        uuid4(), CalculatorProductionInput(type_id=10, settings=CalculatorQuery())
    )
    root, component, _ = row.stages
    await chain.update_stage(
        row.user_id, row.id, component.id, StageDetails(manufacturing_runs=2, actual_units=1)
    )
    estimator = ProductionEstimateService(
        chain._productions, chain._recipes, AsyncMock(spec=ShoppingService)
    )
    result = await estimator.get_purchase_list(
        row.user_id,
        row.id,
        PurchaseListInput(kind="materials", stage_id=root.id, manufacturing_runs=1),
    )
    assert [(material.type_id, material.quantity) for material in result.materials] == [
        (20, 2),
        (50, 2),
    ]


async def test_buy_build_toggle_is_reversible_and_keeps_expenses_and_branch() -> None:
    chain = make_chain()
    row = await chain.create_from_calculator(
        uuid4(), CalculatorProductionInput(type_id=10, settings=CalculatorQuery())
    )
    root, component, intermediate = row.stages
    row = await chain._productions.save_entry(
        row.user_id,
        row.id,
        EntryInput(kind="manufacturing", amount=Decimal(9), stage_id=intermediate.id),
    )
    before = row.model_copy(deep=True)
    row = await chain.set_stage_source(row.user_id, row.id, component.id, "buy")
    assert row.stages[0].materials[0].buy_instead
    assert row.entries == before.entries
    assert len(row.stages) == 3
    assert row.totals["cost"] == 9
    estimator = ProductionEstimateService(
        chain._productions, chain._recipes, AsyncMock(spec=ShoppingService)
    )
    result = await estimator.get_purchase_list(
        row.user_id,
        row.id,
        PurchaseListInput(kind="materials", stage_id=root.id, manufacturing_runs=1),
    )
    assert [(m.type_id, m.quantity) for m in result.materials] == [(20, 3), (50, 2)]
    row = await chain.set_stage_source(row.user_id, row.id, component.id, "build")
    assert row.stages[1:] == before.stages[1:]
    assert not row.stages[0].materials[0].buy_instead
    result = await estimator.get_purchase_list(
        row.user_id,
        row.id,
        PurchaseListInput(kind="materials", stage_id=root.id, manufacturing_runs=1),
    )
    assert [(m.type_id, m.quantity) for m in result.materials] == [(50, 2)]
    with pytest.raises(ProductionError):
        await chain.set_stage_source(uuid4(), row.id, component.id, "buy")
    with pytest.raises(ProductionError):
        await chain.set_stage_source(row.user_id, row.id, root.id, "buy")
