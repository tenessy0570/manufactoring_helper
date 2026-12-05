from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.domains.local_supply.cargo import SupplyCargoGate, SupplyCargoService
from app.domains.local_supply.models import (
    SupplyCargoRequest,
    SupplyItem,
    SupplyReport,
    SystemDetails,
)
from app.domains.local_supply.service import LocalSupplyService
from app.domains.market.models import BuyPriceLevel, MarketPrice
from app.domains.market.quotes import MarketQuoteReader
from app.domains.trading.models import TradeMetadata
from app.domains.trading.repository import TradingRepository
from tests.helpers import make_settings


def dependencies() -> tuple[AsyncMock, AsyncMock, AsyncMock, SupplyCargoRequest]:
    now = datetime.now(UTC)
    supply = AsyncMock(spec=LocalSupplyService)
    supply.analyze.return_value = SupplyReport(
        system=SystemDetails(
            system_id=1,
            name="One",
            security=0.4,
            region_id=2,
            station_ids=[3],
            station_names={3: "Station"},
        ),
        checked_at=now,
        references=3,
        inspected=3,
        failed_killmails=0,
        items=[
            SupplyItem(
                type_id=34,
                name="Tritanium",
                losses=3,
                destroyed=10,
                dropped=0,
                pilots=3,
                days=2,
                local_stock=0,
                market_absent=True,
                market_complete=True,
                sale_price=150,
            )
        ],
        warnings=[],
    )
    quotes = AsyncMock(spec=MarketQuoteReader)
    quotes.get_quotes.return_value = {
        34: MarketPrice(
            type_id=34,
            hub_id="amarr",
            sell_price=100,
            sell_levels=[BuyPriceLevel(price=100, volume=3)],
            synced_at=now,
            expires_at=now + timedelta(days=1),
        )
    }
    metadata = AsyncMock(spec=TradingRepository)
    metadata.get_metadata.return_value = TradeMetadata(
        type_id=34,
        name="Tritanium",
        volume_m3=Decimal(1),
        updated_at=now,
        expires_at=now + timedelta(days=1),
    )
    query = SupplyCargoRequest(systems=["One"], capacity_m3=10, budget=1000)
    return supply, quotes, metadata, query


async def test_cargo_refreshes_reports_and_respects_source_stock() -> None:
    supply, quotes, metadata, query = dependencies()
    plan = await SupplyCargoService(
        supply, quotes, metadata, make_settings(), SupplyCargoGate()
    ).build_plan(query)
    assert plan.lines[0].quantity == 3
    assert plan.lines[0].station_id == 3
    assert plan.investment == 300
    assert plan.profit == 150
    supply.analyze.assert_awaited_once()
    assert supply.analyze.await_args.args[0].fw_faction == query.fw_faction


async def test_incomplete_market_never_becomes_confirmed_shortage() -> None:
    supply, quotes, metadata, query = dependencies()
    supply.analyze.return_value.items[0].market_complete = False
    plan = await SupplyCargoService(
        supply, quotes, metadata, make_settings(), SupplyCargoGate()
    ).build_plan(query)
    assert plan.lines == []
    assert any("Incomplete local market" in warning for warning in plan.warnings)


async def test_unknown_volume_and_stale_source_are_excluded() -> None:
    supply, quotes, metadata, query = dependencies()
    metadata.get_metadata.return_value = None
    service = SupplyCargoService(supply, quotes, metadata, make_settings(), SupplyCargoGate())
    assert (await service.build_plan(query)).lines == []
    metadata.get_metadata.return_value = TradeMetadata(
        type_id=34,
        name="Tritanium",
        volume_m3=1,
        updated_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    quotes.get_quotes.return_value[34].synced_at = datetime.now(UTC) - timedelta(days=1)
    plan = await service.build_plan(query)
    assert plan.lines == []
    assert any("stale source" in warning for warning in plan.warnings)


async def test_station_is_selected_from_observed_market_references() -> None:
    supply, quotes, metadata, query = dependencies()
    report = supply.analyze.return_value
    report.system.station_ids = [2, 3]
    report.items[0].station_id = 3
    plan = await SupplyCargoService(
        supply, quotes, metadata, make_settings(), SupplyCargoGate()
    ).build_plan(query)
    assert plan.lines[0].station_id == 3


async def test_no_station_is_excluded_without_manual_input() -> None:
    supply, quotes, metadata, query = dependencies()
    supply.analyze.return_value.system.station_ids = []
    plan = await SupplyCargoService(
        supply, quotes, metadata, make_settings(), SupplyCargoGate()
    ).build_plan(query)
    assert plan.lines == []


def test_cargo_rejects_invalid_limits_and_client_price_payloads() -> None:
    for capacity, budget in [(0, 1), (1, 0), (-1, 1)]:
        with pytest.raises(ValidationError):
            SupplyCargoRequest(systems=["One"], capacity_m3=capacity, budget=budget)
    with pytest.raises(ValidationError):
        SupplyCargoRequest.model_validate(
            {"systems": ["One"], "capacity_m3": 1, "budget": 1, "price": 1}
        )


async def test_cargo_api_validates_and_returns_plan() -> None:
    import httpx
    from dishka import Provider, Scope, make_async_container

    from app.domains.local_supply.models import SupplyCargoPlan
    from app.domains.local_supply.router import router as prototype_router
    from app.main import create_app

    service = AsyncMock(spec=SupplyCargoService)
    service.build_plan.return_value = SupplyCargoPlan(
        source_hub="amarr", capacity_m3=10, budget=100
    )
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(lambda: service, provides=SupplyCargoService)
    container = make_async_container(provider)
    app = create_app(container, make_settings(), require_login=False)
    app.include_router(prototype_router)  # Test dormant endpoints explicitly.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app),
        base_url="http://test",
    ) as client:
        payload = {"systems": ["One"], "capacity_m3": 10, "budget": 100}
        response = await client.post("/api/v1/local-supply/cargo", json=payload)
        assert response.status_code == 200
        assert response.json()["budget"] == "100"
        response = await client.post("/api/v1/local-supply/cargo", json={**payload, "price": 1})
        assert response.status_code == 422
    await container.close()
