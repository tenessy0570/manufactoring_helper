import asyncio
from abc import ABC, abstractmethod

from pydantic import TypeAdapter

from app.core.application_errors import ApplicationError, ErrorKind
from app.core.config import Settings
from app.domains.local_supply.enums import FWFaction, WarzoneFaction
from app.domains.local_supply.models import (
    ActiveSystem,
    Killmail,
    LocalOrder,
    LossReference,
    MarketStock,
    SystemDetails,
)
from app.infrastructure.http import ResilientHttpClient


class SupplyGateway(ABC):
    @abstractmethod
    async def find_active_systems(
        self, faction: FWFaction = FWFaction.AMARR
    ) -> list[ActiveSystem]: ...
    @abstractmethod
    async def resolve_system(
        self, name: str, faction: FWFaction = FWFaction.AMARR
    ) -> SystemDetails: ...
    @abstractmethod
    async def get_losses(self, system_id: int) -> list[LossReference]: ...
    @abstractmethod
    async def get_killmail(self, reference: LossReference) -> Killmail: ...
    @abstractmethod
    async def get_ship_groups(self, type_ids: list[int]) -> dict[int, int]: ...
    @abstractmethod
    async def get_stock(self, region_id: int, type_id: int) -> MarketStock: ...


class PublicSupplyGateway(SupplyGateway):
    def __init__(
        self, esi: ResilientHttpClient, zkill: ResilientHttpClient, settings: Settings
    ) -> None:
        self._esi, self._zkill, self._settings = esi, zkill, settings
        self._slots = asyncio.Semaphore(settings.local_supply_concurrency)

    async def _get_warzone(self, faction: FWFaction) -> dict[int, str]:
        data = await self._esi.get_json("/fw/systems/")
        factions = {int(faction): faction.name.title() for faction in WarzoneFaction}
        return {
            row["solar_system_id"]: factions.get(row["occupier_faction_id"], "Unknown")
            for row in data
            if row["owner_faction_id"] in factions
            and row["occupier_faction_id"] == faction.faction_id
        }

    async def find_active_systems(self, faction: FWFaction = FWFaction.AMARR) -> list[ActiveSystem]:
        warzone = await self._get_warzone(faction)
        activity = await self._esi.get_json("/universe/system_kills/")
        rows = sorted(
            (row for row in activity if row["system_id"] in warzone),
            key=lambda row: row["ship_kills"],
            reverse=True,
        )[: self._settings.local_supply_system_limit]
        if not rows:
            return []
        names = await self._esi.post_json("/universe/names/", [row["system_id"] for row in rows])
        lookup = {row["id"]: row["name"] for row in names}
        return [
            ActiveSystem(
                system_id=row["system_id"],
                name=lookup.get(row["system_id"], "Name unavailable"),
                ship_kills=row["ship_kills"],
                faction=warzone[row["system_id"]],
            )
            for row in rows
        ]

    async def resolve_system(
        self, name: str, faction: FWFaction = FWFaction.AMARR
    ) -> SystemDetails:
        result = await self._esi.post_json("/universe/ids/", [name.strip()])
        systems = result.get("systems", [])
        if not systems:
            raise ApplicationError(
                ErrorKind.INVALID_INPUT, "System not found. Enter its exact name."
            )
        system_id = systems[0]["id"]
        if system_id not in await self._get_warzone(faction):
            raise ApplicationError(
                ErrorKind.INVALID_INPUT, "Choose a FW system controlled by the selected faction."
            )
        system = await self._esi.get_json(f"/universe/systems/{system_id}/")
        constellation = await self._esi.get_json(
            "/universe/constellations/" + str(system["constellation_id"]) + "/"
        )
        station_ids = system.get("stations", [])
        station_names = (
            await self._esi.post_json("/universe/names/", station_ids) if station_ids else []
        )
        return SystemDetails(
            system_id=system_id,
            name=system["name"],
            security=system["security_status"],
            region_id=constellation["region_id"],
            station_ids=station_ids,
            station_names={row["id"]: row["name"] for row in station_names},
        )

    async def get_losses(self, system_id: int) -> list[LossReference]:
        data = await self._zkill.get_json(f"/api/systemID/{system_id}/npc/0/pastSeconds/604800/")
        references = []
        for row in data:
            reference = LossReference.model_validate(row)
            if reference.zkb.npc is True:
                continue
            if "victim" in row:
                reference.killmail = Killmail.model_validate(row)
            references.append(reference)
        return references

    async def get_killmail(self, reference: LossReference) -> Killmail:
        if reference.killmail is not None:
            return reference.killmail
        async with self._slots:
            digest = reference.zkb.hash
            if not isinstance(digest, str) or not digest.isalnum():
                raise ValueError("Invalid killmail reference")
            data = await self._esi.get_json(f"/killmails/{reference.killmail_id}/{digest}/")
            return Killmail.model_validate(data)

    async def get_ship_groups(self, type_ids: list[int]) -> dict[int, int]:
        async def get_group(type_id: int) -> tuple[int, int | None]:
            async with self._slots:
                try:
                    data = await self._esi.get_json(f"/universe/types/{type_id}/")
                    return type_id, int(data["group_id"])
                except Exception:
                    return type_id, None

        rows = await asyncio.gather(*(get_group(type_id) for type_id in sorted(set(type_ids))))
        return {type_id: group for type_id, group in rows if group is not None}

    async def get_stock(self, region_id: int, type_id: int) -> MarketStock:
        async with self._slots:
            orders = []
            pages = 1
            for page in range(1, self._settings.local_supply_market_pages + 1):
                response = await self._esi.request(
                    "GET",
                    f"/markets/{region_id}/orders/",
                    params={"type_id": type_id, "order_type": "sell", "page": page},
                )
                orders.extend(TypeAdapter(list[LocalOrder]).validate_python(response.json()))
                page_count = response.headers.get("X-Pages")
                if page_count is None:
                    return MarketStock(orders=orders, complete=False)
                pages = int(page_count)
                if page >= pages:
                    break
            return MarketStock(orders=orders, complete=page >= pages)
