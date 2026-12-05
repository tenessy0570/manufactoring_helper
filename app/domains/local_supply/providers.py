from collections.abc import AsyncIterator

import httpx
from dishka import Provider, Scope, provide

from app.core.config import Settings
from app.domains.catalog.names import ItemNameService
from app.domains.local_supply.cargo import SupplyCargoGate, SupplyCargoService
from app.domains.local_supply.gateway import PublicSupplyGateway, SupplyGateway
from app.domains.local_supply.service import LocalSupplyService, SupplyAnalysisGate
from app.domains.manufacturing.repository import ManufacturingRepository
from app.infrastructure.http import ResilientHttpClient


class LocalSupplyProvider(Provider):
    gate = provide(SupplyAnalysisGate, scope=Scope.APP)
    cargo_gate = provide(SupplyCargoGate, scope=Scope.APP)
    cargo = provide(SupplyCargoService, scope=Scope.REQUEST)

    @provide(scope=Scope.APP)
    async def provide_gateway(self, settings: Settings) -> AsyncIterator[SupplyGateway]:
        # Public legacy routes have stable schemas; current compatibility-date routes can differ.
        async with (
            httpx.AsyncClient(
                base_url=settings.esi_base_url,
                timeout=settings.http_timeout_seconds,
                headers={"User-Agent": settings.esi_user_agent},
            ) as esi_http,
            httpx.AsyncClient(
                base_url=settings.zkill_base_url,
                timeout=settings.http_timeout_seconds,
                headers={"User-Agent": settings.esi_user_agent, "Accept-Encoding": "gzip"},
            ) as zkill_http,
        ):
            yield PublicSupplyGateway(
                ResilientHttpClient(esi_http, settings.local_supply_concurrency, 1),
                ResilientHttpClient(zkill_http, 1, 1),
                settings,
            )

    @provide(scope=Scope.REQUEST)
    def provide_service(
        self,
        gateway: SupplyGateway,
        names: ItemNameService,
        repository: ManufacturingRepository,
        settings: Settings,
        gate: SupplyAnalysisGate,
    ) -> LocalSupplyService:
        return LocalSupplyService(gateway, names, repository, settings, gate)
