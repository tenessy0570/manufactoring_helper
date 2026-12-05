from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from dishka import Provider, Scope, make_async_container

from app.core.di import create_container
from app.domains.catalog.models import ItemNamesResult
from app.domains.catalog.names import ItemNameService
from app.domains.local_supply.cargo import SupplyCargoService
from app.domains.local_supply.enums import FWFaction
from app.domains.local_supply.gateway import PublicSupplyGateway, SupplyGateway
from app.domains.local_supply.models import (
    Killmail,
    KillMetadata,
    LocalOrder,
    LossReference,
    MarketStock,
    SupplyQuery,
    SystemDetails,
)
from app.domains.local_supply.providers import LocalSupplyProvider
from app.domains.local_supply.router import router as prototype_router
from app.domains.local_supply.service import LocalSupplyService
from app.domains.manufacturing.repository import ManufacturingRepository
from app.infrastructure.esi import EsiClient
from app.infrastructure.http import ResilientHttpClient
from app.main import create_app
from tests.domains.market.test_market import price
from tests.helpers import make_settings


def dependencies() -> tuple[AsyncMock, AsyncMock, AsyncMock]:
    gateway = AsyncMock(spec=SupplyGateway)
    gateway.resolve_system.return_value = SystemDetails(
        system_id=1, name="Example", security=0.8, region_id=2, station_ids=[3]
    )
    gateway.get_ship_groups.return_value = {100: 25}
    gateway.get_losses.return_value = [
        LossReference(killmail_id=10, zkb=KillMetadata(hash="abc")),
        LossReference(killmail_id=10, zkb=KillMetadata(hash="abc")),
    ]
    gateway.get_killmail.return_value = Killmail(
        killmail_id=10,
        killmail_time=datetime.now(UTC),
        solar_system_id=1,
        victim={
            "ship_type_id": 100,
            "character_id": 999,
            "items": [
                {"type_id": 101, "quantity_destroyed": 2, "quantity_dropped": 1, "flag": 11},
                {"type_id": 102, "quantity_destroyed": 50, "flag": 5},
            ],
        },
    )
    gateway.get_stock.return_value = MarketStock(
        complete=True,
        orders=[
            LocalOrder(location_id=3, price=200, volume_remain=4),
            LocalOrder(location_id=4, price=1, volume_remain=999),
        ],
    )
    names = AsyncMock(spec=ItemNameService)
    names.resolve.return_value = ItemNamesResult(
        names={100: "Ship", 101: "Module"}, missing_type_ids=[]
    )
    repository = AsyncMock(spec=ManufacturingRepository)
    repository.get_quotes.return_value = {
        100: price(100, sell_price="100"),
        101: price(101, sell_price="100"),
    }
    return gateway, names, repository


async def test_loss_counts_deduplication_cargo_exclusion_and_local_market() -> None:
    gateway, names, repository = dependencies()
    result = await LocalSupplyService(gateway, names, repository, make_settings()).analyze(
        SupplyQuery(system_name="Example")
    )
    assert result.inspected == 1
    assert {item.type_id for item in result.items} == {100, 101}
    module = next(item for item in result.items if item.type_id == 101)
    assert (module.destroyed, module.dropped, module.losses, module.pilots, module.days) == (
        2,
        1,
        1,
        1,
        1,
    )
    assert module.local_stock == 4
    assert module.local_price == Decimal(200)
    assert module.markup_pct == Decimal(100)
    assert module.profit_per_unit == Decimal(100)
    assert module.trial_profit == Decimal(500)
    repository.get_quotes.assert_awaited_once_with("amarr", [101, 100])
    gateway.get_killmail.assert_awaited_once()


async def test_failed_market_does_not_claim_zero_stock() -> None:
    gateway, names, repository = dependencies()
    gateway.get_stock.side_effect = RuntimeError("private upstream details")
    result = await LocalSupplyService(gateway, names, repository, make_settings()).analyze(
        SupplyQuery(system_name="Example")
    )
    assert all(item.local_stock is None and not item.market_complete for item in result.items)
    assert "private" not in result.model_dump_json()


async def test_old_or_wrong_system_losses_are_excluded() -> None:
    gateway, names, repository = dependencies()
    gateway.get_killmail.return_value.killmail_time = datetime.now(UTC) - timedelta(days=8)
    result = await LocalSupplyService(gateway, names, repository, make_settings()).analyze(
        SupplyQuery(system_name="Example")
    )
    assert result.inspected == 0
    assert result.items == []
    gateway.get_stock.assert_not_awaited()


async def test_no_station_and_failed_killmail_are_partial() -> None:
    gateway, names, repository = dependencies()
    gateway.resolve_system.return_value.station_ids = []
    gateway.get_killmail.side_effect = RuntimeError("private")
    result = await LocalSupplyService(gateway, names, repository, make_settings()).analyze(
        SupplyQuery(system_name="Example")
    )
    assert result.failed_killmails == 1
    assert any("No NPC stations" in warning for warning in result.warnings)
    gateway.get_stock.assert_not_awaited()


async def test_gateway_full_killmail_avoids_extra_requests_and_partial_market() -> None:
    esi = AsyncMock(spec=EsiClient)
    payload = {
        "killmail_id": 1,
        "killmail_time": datetime.now(UTC).isoformat(),
        "solar_system_id": 2,
        "victim": {
            "ship_type_id": 3,
            "items": [{"item_type_id": 4, "flag": 11, "quantity_destroyed": 1}],
        },
        "zkb": {"hash": "abc", "npc": False, "labels": ["npc"]},
    }
    async with httpx.AsyncClient(
        base_url="https://example.test",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[payload])),
    ) as client:
        gateway = PublicSupplyGateway(
            esi, ResilientHttpClient(client, 1, 0), make_settings(local_supply_market_pages=1)
        )
        references = await gateway.get_losses(2)
        assert (await gateway.get_killmail(references[0])).victim.ship_type_id == 3
        esi.get_json.assert_not_awaited()
        esi.request.return_value = httpx.Response(200, json=[], headers={"X-Pages": "2"})
        assert not (await gateway.get_stock(2, 3)).complete


async def test_api_validation_auth_and_dependency_wiring() -> None:
    settings = make_settings()
    container = create_container(settings, LocalSupplyProvider())
    async with container() as scope:
        assert isinstance(await scope.get(LocalSupplyService), LocalSupplyService)
        assert isinstance(await scope.get(SupplyCargoService), SupplyCargoService)
    await container.close()
    gateway, names, repository = dependencies()
    service = LocalSupplyService(gateway, names, repository, settings)
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(lambda: service, provides=LocalSupplyService)
    container = make_async_container(provider)
    app = create_app(container, settings, require_login=False)
    app.include_router(prototype_router)  # Test dormant endpoints explicitly.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app),
        base_url="http://test",
    ) as client:
        assert (await client.get("/local-supply")).status_code == 404
        assert (
            await client.get("/api/v1/local-supply/report?system_name=Example")
        ).status_code == 200
        assert (await client.get("/api/v1/local-supply/report?system_name=x")).status_code == 422
    await container.close()


async def test_non_small_ship_losses_do_not_become_supply_candidates() -> None:
    gateway, names, repository = dependencies()
    gateway.get_ship_groups.return_value = {100: 27}
    result = await LocalSupplyService(gateway, names, repository, make_settings()).analyze(
        SupplyQuery(system_name="Example")
    )
    assert result.inspected == 1
    assert result.inspected_small_ships == 0
    assert result.items == []
    repository.get_quotes.assert_not_awaited()


async def test_scenario_profit_includes_tax_hauling_and_trial_size() -> None:
    gateway, names, repository = dependencies()
    gateway.get_stock.return_value = MarketStock(complete=False, orders=[])
    result = await LocalSupplyService(gateway, names, repository, make_settings()).analyze(
        SupplyQuery(
            system_name="Example",
            scenario_markup_pct=20,
            sales_tax_pct=10,
            haul_per_unit=5,
            trial_units=5,
        )
    )
    for item in result.items:
        assert item.price_basis == "scenario"
        assert item.sale_price == 120
        assert item.profit_per_unit == 3
        assert item.trial_investment == 525
        assert item.trial_profit == 15
        assert not item.market_complete


async def test_fw_activity_excludes_other_warzones_and_uses_ship_losses() -> None:
    esi = AsyncMock(spec=EsiClient)
    esi.get_json.side_effect = [
        [
            {"solar_system_id": 1, "owner_faction_id": 500003, "occupier_faction_id": 500002},
            {"solar_system_id": 2, "owner_faction_id": 500001, "occupier_faction_id": 500004},
        ],
        [
            {"system_id": 2, "ship_kills": 1000, "npc_kills": 1},
            {"system_id": 1, "ship_kills": 5, "npc_kills": 5000},
        ],
    ]
    esi.post_json.return_value = [{"id": 1, "name": "Example"}]
    async with httpx.AsyncClient(base_url="https://example.test") as client:
        gateway = PublicSupplyGateway(esi, ResilientHttpClient(client, 1, 0), make_settings())
        rows = await gateway.find_active_systems(FWFaction.MINMATAR)
        assert [row.system_id for row in rows] == [1]
        assert rows[0].ship_kills == 5
        assert rows[0].faction == "Minmatar"


async def test_outside_warzone_system_is_rejected() -> None:
    from app.core.application_errors import ApplicationError

    esi = AsyncMock(spec=EsiClient)
    esi.post_json.return_value = {"systems": [{"id": 42}]}
    esi.get_json.return_value = []
    async with httpx.AsyncClient(base_url="https://example.test") as client:
        gateway = PublicSupplyGateway(esi, ResilientHttpClient(client, 1, 0), make_settings())
        with pytest.raises(ApplicationError, match="selected faction"):
            await gateway.resolve_system("Outside")


@pytest.mark.parametrize(
    ("faction", "faction_id"),
    [
        (FWFaction.AMARR, 500003),
        (FWFaction.CALDARI, 500001),
        (FWFaction.MINMATAR, 500002),
        (FWFaction.GALLENTE, 500004),
    ],
)
async def test_all_four_factions_filter_by_current_control(
    faction: FWFaction, faction_id: int
) -> None:
    esi = AsyncMock(spec=EsiClient)
    ids = [500003, 500001, 500002, 500004]
    esi.get_json.side_effect = [
        [
            {"solar_system_id": value, "owner_faction_id": value, "occupier_faction_id": value}
            for value in ids
        ],
        [{"system_id": value, "ship_kills": 10} for value in ids],
    ]
    esi.post_json.return_value = [{"id": faction_id, "name": "Example"}]
    async with httpx.AsyncClient(base_url="https://example.test") as client:
        gateway = PublicSupplyGateway(esi, ResilientHttpClient(client, 1, 0), make_settings())
        rows = await gateway.find_active_systems(faction)
        assert [row.system_id for row in rows] == [faction_id]


async def test_prototype_is_not_exposed_by_default_application() -> None:
    container = make_async_container()
    app = create_app(container, make_settings(), require_login=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        for path in [
            "/local-supply",
            "/api/v1/local-supply/systems",
            "/api/v1/local-supply/report?system_name=Auga",
        ]:
            assert (await client.get(path)).status_code == 404
        assert (await client.post("/api/v1/local-supply/cargo", json={})).status_code == 404
    await container.close()
