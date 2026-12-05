import asyncio
import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.config import Settings
from app.domains.catalog.names import ItemNameService, ItemNamesUnavailableError
from app.domains.local_supply.enums import SmallShipGroup, SupplyPriceBasis
from app.domains.local_supply.gateway import SupplyGateway
from app.domains.local_supply.models import Killmail, SupplyItem, SupplyQuery, SupplyReport
from app.domains.manufacturing.repository import ManufacturingRepository

logger = logging.getLogger(__name__)


class SupplyAnalysisGate:
    def __init__(self) -> None:
        self.slots = asyncio.Semaphore(1)


class LocalSupplyService:
    def __init__(
        self,
        gateway: SupplyGateway,
        names: ItemNameService,
        repository: ManufacturingRepository,
        settings: Settings,
        gate: SupplyAnalysisGate | None = None,
    ) -> None:
        self._gateway, self._names, self._repository, self._settings = (
            gateway,
            names,
            repository,
            settings,
        )
        self._analysis_slot = (gate or SupplyAnalysisGate()).slots

    async def analyze(self, query: SupplyQuery) -> SupplyReport:
        async with self._analysis_slot:
            return await self._analyze(query)

    async def _analyze(self, query: SupplyQuery) -> SupplyReport:
        now = datetime.now(UTC)
        system = await self._gateway.resolve_system(query.system_name, query.fw_faction)
        references = await self._gateway.get_losses(system.system_id)
        references = list({row.killmail_id: row for row in references}.values())
        results = await asyncio.gather(
            *(
                self._gateway.get_killmail(row)
                for row in references[: self._settings.local_supply_kill_limit]
            ),
            return_exceptions=True,
        )
        kills = [
            row
            for row in results
            if isinstance(row, Killmail)
            and row.solar_system_id == system.system_id
            and now - timedelta(days=7) <= row.killmail_time <= now
        ]
        failed = sum(isinstance(row, BaseException) for row in results)
        inspected = len(kills)
        groups = await self._gateway.get_ship_groups([kill.victim.ship_type_id for kill in kills])
        unknown_groups = sum(kill.victim.ship_type_id not in groups for kill in kills)
        kills = [
            kill for kill in kills if groups.get(kill.victim.ship_type_id) in set(SmallShipGroup)
        ]
        amounts: dict[int, list[int]] = defaultdict(lambda: [0, 0])
        occurrences: dict[int, set[int]] = defaultdict(set)
        pilots: dict[int, set[int]] = defaultdict(set)
        days: dict[int, set[str]] = defaultdict(set)
        for kill in kills:
            values = [(kill.victim.ship_type_id, 1, 0)]
            # Include fitted modules, charges, rigs and deployed/drone-bay supplies; exclude cargo.
            values.extend(
                (item.type_id, item.quantity_destroyed, item.quantity_dropped)
                for item in kill.victim.items
                if 11 <= item.flag <= 35
                or item.flag == 87
                or 92 <= item.flag <= 99
                or 125 <= item.flag <= 132
            )
            for type_id, destroyed, dropped in values:
                if destroyed + dropped <= 0:
                    continue
                amounts[type_id][0] += destroyed
                amounts[type_id][1] += dropped
                occurrences[type_id].add(kill.killmail_id)
                if kill.victim.character_id:
                    pilots[type_id].add(kill.victim.character_id)
                days[type_id].add(kill.killmail_time.date().isoformat())
        ids = sorted(
            amounts,
            key=lambda key: (
                -len(days[key]),
                -len(pilots[key]),
                -len(occurrences[key]),
                -amounts[key][0],
                key,
            ),
        )[: self._settings.local_supply_item_limit]
        warnings = [
            (
                "Published PvP losses are an incomplete sample, not confirmed purchases. "
                "Warzone membership does not prove that a loss involved enlisted militia."
            ),
            (
                "Latest sampled losses only; no daily sales forecast. "
                "Dropped items may be recovered. "
                "Markets cover NPC stations in this system only."
            ),
        ]
        if len(references) > len(results):
            warnings.append("Loss sample is capped; older published losses were not inspected.")
        if unknown_groups:
            warnings.append("Some hull types could not be classified; they were excluded.")
        if failed:
            warnings.append("Some killmails could not be loaded. Counts are partial.")
        warnings.append("Confirm docking access and transport safety before supplying a station.")
        if not system.station_ids:
            warnings.append(
                "No NPC stations in this system. Player-structure markets are not included."
            )
        try:
            names = (await self._names.resolve(ids)).names if ids else {}
        except ItemNamesUnavailableError:
            names = {}
            warnings.append("Some item names could not be resolved.")
        quotes = await self._repository.get_quotes(query.source_hub, ids) if ids else {}
        stocks = (
            await asyncio.gather(
                *(self._gateway.get_stock(system.region_id, type_id) for type_id in ids),
                return_exceptions=True,
            )
            if system.station_ids
            else [None] * len(ids)
        )
        items = []
        for type_id, stock in zip(ids, stocks, strict=True):
            item = SupplyItem(
                type_id=type_id,
                name=names.get(type_id, "Name unavailable"),
                losses=len(occurrences[type_id]),
                destroyed=amounts[type_id][0],
                dropped=amounts[type_id][1],
                pilots=len(pilots[type_id]),
                days=len(days[type_id]),
                evidence_ids=sorted(occurrences[type_id], reverse=True)[:5],
            )
            if stock is not None and not isinstance(stock, BaseException):
                local = [
                    order
                    for order in stock.orders
                    if order.location_id in system.station_ids and not order.is_buy_order
                ]
                item.market_complete = stock.complete
                item.local_stock = sum(order.volume_remain for order in local)
                item.market_absent = stock.complete and item.local_stock == 0
                item.local_orders = len(local)
                item.local_price = min((order.price for order in local), default=None)
            quote = quotes.get(type_id)
            if quote is not None:
                item.source_price = quote.sell_price
                item.source_stale = quote.synced_at + self._settings.refresh_policy.market <= now
                if (
                    item.local_price is not None
                    and item.source_price is not None
                    and item.source_price > 0
                ):
                    item.markup_pct = (item.local_price / item.source_price - Decimal(1)) * 100
            if (
                stock is not None
                and not isinstance(stock, BaseException)
                and item.local_price is not None
            ):
                best = min(local, key=lambda order: order.price)
                item.station_id = best.location_id
                item.station_name = system.station_names.get(best.location_id, "NPC station")
            if item.source_price is not None and item.source_price > 0:
                item.sale_price = item.local_price or item.source_price * (
                    1 + query.scenario_markup_pct / 100
                )
                item.price_basis = (
                    SupplyPriceBasis.LOCAL_LISTING
                    if item.local_price is not None
                    else SupplyPriceBasis.SCENARIO
                )
                item.profit_per_unit = (
                    item.sale_price * (1 - query.sales_tax_pct / 100)
                    - item.source_price
                    - query.haul_per_unit
                )
                item.trial_investment = (
                    item.source_price + query.haul_per_unit
                ) * query.trial_units
                item.trial_profit = item.profit_per_unit * query.trial_units
            items.append(item)
        return SupplyReport(
            system=system,
            checked_at=now,
            references=len(references),
            inspected=inspected,
            inspected_small_ships=len(kills),
            source_hub=query.source_hub,
            failed_killmails=failed,
            items=items,
            warnings=warnings,
        )
