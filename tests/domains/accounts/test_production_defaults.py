from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from dishka import Provider, Scope, make_async_container
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.repository import SQLAlchemyUnitOfWork, UnitOfWork
from app.domains.accounts.models import ProductionDefaults
from app.domains.accounts.preferences import ProductionDefaultsService
from app.domains.accounts.preferences_repository import (
    ProductionDefaultsRepository,
    SQLProductionDefaultsRepository,
)
from app.domains.accounts.repository import SQLAccountRepository
from app.domains.accounts.service import AccountService
from app.domains.catalog.repository import ItemTypeRepository
from app.domains.invention.shopping import ShoppingService
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.production.models import EstimateInput, ProductionCreate
from app.domains.production.repository import SQLProductionRepository
from app.domains.production.service import ProductionEstimateService, ProductionService
from app.main import create_app
from tests.domains.accounts.test_accounts import Limiter, credentials, make_user
from tests.domains.catalog.test_catalog import item
from tests.domains.manufacturing.test_manufacturing import recipe_state
from tests.domains.manufacturing.test_manufacturing import session as session
from tests.domains.market.test_market import price
from tests.helpers import make_settings


async def test_defaults_snapshot_and_estimates_preserve_explicit_zero(
    session: AsyncSession,
) -> None:
    work = SQLAlchemyUnitOfWork(session)
    accounts = AccountService(SQLAccountRepository(session), work, Limiter())
    user = await make_user(accounts, "pref-owner", False)
    other = await make_user(accounts, "pref-other", False)
    defaults = ProductionDefaultsService(SQLProductionDefaultsRepository(session), work)
    assert await defaults.get_defaults(user.id) == ProductionDefaults()
    await defaults.save_defaults(
        user.id,
        ProductionDefaults(
            buy_broker_fee=Decimal(2), facility_tax=Decimal(2), system_cost_index=Decimal(3)
        ),
    )
    assert await defaults.get_defaults(other.id) == ProductionDefaults()
    catalog = AsyncMock(spec=ItemTypeRepository)
    catalog.find.return_value = [item(10)]
    productions = ProductionService(
        SQLProductionRepository(session), catalog, work, production_defaults=defaults
    )
    row = await productions.create(user.id, ProductionCreate(type_id=10))
    assert row.estimate_settings is not None
    assert row.estimate_settings.buy_broker_fee == 2
    assert row.estimate_settings.facility_tax == 2
    await defaults.save_defaults(
        user.id, ProductionDefaults(buy_broker_fee=Decimal(5), facility_tax=Decimal(7))
    )
    old = await productions.get(user.id, row.id)
    assert old.estimate_settings is not None
    assert old.estimate_settings.facility_tax == 2
    fresh = await productions.create(user.id, ProductionCreate(type_id=10))
    assert fresh.estimate_settings is not None
    assert fresh.estimate_settings.facility_tax == 7
    other_row = await productions.create(other.id, ProductionCreate(type_id=10))
    assert other_row.estimate_settings is not None
    assert other_row.estimate_settings.facility_tax == 0
    market = AsyncMock(spec=ManufacturingRepository)
    market.get_recipes.return_value = {10: recipe_state()}
    market.get_quotes.return_value = {34: price(34, buy_price="2", sell_price="3")}
    estimator = ProductionEstimateService(productions, market, AsyncMock(spec=ShoppingService))
    result = await estimator.estimate_cost(
        user.id, row.id, EstimateInput(kind="manufacturing", manufacturing_runs=1)
    )
    assert result.amount == 9
    result = await estimator.estimate_cost(
        user.id,
        row.id,
        EstimateInput(
            kind="manufacturing",
            manufacturing_runs=1,
            facility_tax=Decimal(0),
            system_cost_index=Decimal(0),
        ),
    )
    assert result.amount == 4
    result = await estimator.estimate_cost(
        user.id,
        row.id,
        EstimateInput(kind="materials", manufacturing_runs=1, material_order_type="buy"),
    )
    assert result.amount == Decimal("20.40")
    assert (await productions.get(user.id, row.id)).entries == []


async def test_defaults_api_ownership_validation_and_persistence(session: AsyncSession) -> None:
    work = SQLAlchemyUnitOfWork(session)
    accounts = AccountService(SQLAccountRepository(session), work, Limiter())
    first = await make_user(accounts, "first-pref", False)
    await make_user(accounts, "second-pref", False)
    preferences = ProductionDefaultsService(SQLProductionDefaultsRepository(session), work)
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(lambda: accounts, provides=AccountService)
    provider.provide(lambda: preferences, provides=ProductionDefaultsService)
    container = make_async_container(provider)
    _, first_token = await accounts.login(credentials("first-pref"), "test")
    _, second_token = await accounts.login(credentials("second-pref"), "test")
    headers = {"X-Requested-With": "XMLHttpRequest"}
    path = "/api/v1/accounts/production-defaults"
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(create_app(container, make_settings())),
            base_url="http://test",
        ) as client:
            assert (await client.get(path)).status_code == 401
            client.cookies.set("eve_session", first_token)
            assert (await client.get(path)).json()["buy_broker_fee"] == "0"
            rates = {
                "buy_broker_fee": "2.1",
                "facility_tax": "0.25",
                "system_cost_index": "6.123456",
            }
            response = await client.put(path, json=rates, headers=headers)
            assert response.status_code == 200
            assert Decimal((await client.get(path)).json()["system_cost_index"]) == Decimal(
                "6.123456"
            )
            for invalid in ["-1", "101", "NaN", "Infinity", "0.1234567"]:
                response = await client.put(
                    path, json={**rates, "facility_tax": invalid}, headers=headers
                )
                assert response.status_code == 422
            assert (
                await client.put(path, json={**rates, "user_id": str(uuid4())}, headers=headers)
            ).status_code == 422
            client.cookies.set("eve_session", second_token)
            assert (await client.get(path)).json()["buy_broker_fee"] == "0"
            await client.put(path, json={"facility_tax": "9"}, headers=headers)
            client.cookies.set("eve_session", first_token)
            assert Decimal((await client.get(path)).json()["facility_tax"]) == Decimal("0.25")
            assert (await preferences.get_defaults(first.id)).buy_broker_fee == Decimal("2.1")
    finally:
        await container.close()


async def test_preference_save_failure_rolls_back() -> None:
    repository = AsyncMock(spec=ProductionDefaultsRepository)
    repository.save.side_effect = RuntimeError("write failed")
    work = AsyncMock(spec=UnitOfWork)
    service = ProductionDefaultsService(repository, work)
    with pytest.raises(RuntimeError):
        await service.save_defaults(uuid4(), ProductionDefaults())
    work.rollback.assert_awaited_once()
    work.commit.assert_not_awaited()
