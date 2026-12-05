import asyncio
from collections import Counter
from datetime import UTC, datetime

from app.core.config import Settings
from app.domains.local_supply.allocation import CargoCandidate, allocate_cargo
from app.domains.local_supply.models import SupplyCargoPlan, SupplyCargoRequest, SupplyQuery
from app.domains.local_supply.service import LocalSupplyService
from app.domains.market.models import BuyPriceLevel
from app.domains.market.quotes import MarketQuoteReader
from app.domains.trading.repository import TradingRepository


class SupplyCargoGate:
    def __init__(self) -> None:
        self.slots = asyncio.Semaphore(1)


class SupplyCargoService:
    def __init__(
        self,
        supply: LocalSupplyService,
        quotes: MarketQuoteReader,
        metadata: TradingRepository,
        settings: Settings,
        gate: SupplyCargoGate,
    ) -> None:
        self._supply, self._quotes, self._metadata, self._settings, self._gate = (
            supply,
            quotes,
            metadata,
            settings,
            gate,
        )

    async def build_plan(self, query: SupplyCargoRequest) -> SupplyCargoPlan:
        async with self._gate.slots:
            return await self._build_plan(query)

    async def _build_plan(self, query: SupplyCargoRequest) -> SupplyCargoPlan:
        reports = {}
        for name in dict.fromkeys(query.systems):
            report = await self._supply.analyze(
                SupplyQuery(
                    **query.model_dump(include=set(SupplyQuery.model_fields) - {"system_name"}),
                    system_name=name,
                )
            )
            reports[report.system.system_id] = report
        destinations = {}
        fallback_stations: set[int] = set()
        for system_id, report in reports.items():
            available = set(report.system.station_ids)
            if not available:
                continue
            references = Counter(
                item.station_id
                for item in report.items
                if item.market_complete and item.station_id in available
            )
            if references:
                destinations[system_id] = min(
                    references, key=lambda station: (-references[station], station)
                )
            else:
                destinations[system_id] = min(available)
                fallback_stations.add(system_id)
        ids = sorted({item.type_id for report in reports.values() for item in report.items})
        quotes = await self._quotes.get_quotes(query.source_hub, ids)
        metadata = {type_id: await self._metadata.get_metadata(type_id) for type_id in ids}
        now = datetime.now(UTC)
        candidates = []
        excluded: Counter[str] = Counter()
        for report in reports.values():
            if report.system.system_id not in destinations:
                excluded["No NPC delivery station"] += 1
                continue
            for item in report.items:
                if item.pilots < query.min_pilots or item.days < query.min_days:
                    continue
                if not item.market_complete or item.local_stock is None:
                    excluded["Incomplete local market"] += 1
                    continue
                if query.absent_only and item.local_stock != 0:
                    continue
                cap = min(query.trial_units, max(0, item.destroyed - item.local_stock))
                if cap == 0 or item.sale_price is None:
                    continue
                detail = metadata.get(item.type_id)
                quote = quotes.get(item.type_id)
                if (
                    detail is None
                    or detail.volume_m3 is None
                    or not detail.volume_m3.is_finite()
                    or detail.volume_m3 <= 0
                    or detail.expires_at <= now
                ):
                    excluded["Missing or stale transport volume"] += 1
                    continue
                if (
                    quote is None
                    or quote.synced_at + self._settings.refresh_policy.market <= now
                    or quote.sell_price is None
                ):
                    excluded["Missing or stale source prices"] += 1
                    continue
                levels = (
                    quote.sell_levels
                    if quote.sell_levels is not None
                    else [BuyPriceLevel(price=quote.sell_price, volume=quote.sell_volume)]
                )
                remaining = cap * len(reports)
                for level_id, level in enumerate(
                    sorted(levels, key=lambda value: value.price)[
                        : self._settings.fw_cargo_source_levels
                    ]
                ):
                    if level.volume <= 0 or remaining <= 0:
                        continue
                    net_sale = item.sale_price * (1 - query.sales_tax_pct / 100)
                    cost = level.price + query.haul_per_unit
                    if net_sale <= cost:
                        break
                    station_id = destinations[report.system.system_id]
                    candidates.append(
                        CargoCandidate(
                            type_id=item.type_id,
                            name=detail.name,
                            system_id=report.system.system_id,
                            system_name=report.system.name,
                            station_id=station_id,
                            station_name=report.system.station_names.get(station_id, "NPC station"),
                            station_estimated=report.system.system_id in fallback_stations,
                            volume=detail.volume_m3,
                            cost=cost,
                            net_sale=net_sale,
                            sale_price=item.sale_price,
                            source_level=level_id,
                            source_available=level.volume,
                            destination_cap=cap,
                            price_basis=item.price_basis,
                        )
                    )
                    remaining -= level.volume
        plan = await asyncio.to_thread(
            allocate_cargo, candidates, query, self._settings.fw_cargo_solver_seconds
        )
        plan.warnings.extend(
            f"{reason}: {count} item/system candidates excluded."
            for reason, count in sorted(excluded.items())
        )
        plan.warnings.append(
            f"Source book cap: {self._settings.fw_cargo_source_levels} price levels per item."
        )
        plan.warnings.extend(
            [
                "Profit is a scenario, not confirmed sales. Only selected systems and items count.",
                "Quantity caps are stock-adjusted loss observations, not a sales forecast.",
                "Source depth is shared. Budget includes hauling; sales tax reduces revenue.",
                "Station choice uses sampled market references, not confirmed sales activity.",
                "Routing, docking access and travel risk are not optimized.",
                "Missing items use your markup scenario. Player-structure markets are not scanned.",
            ]
        )
        if fallback_stations:
            plan.warnings.append(
                f"{len(fallback_stations)} systems lack market-center evidence; "
                "suggested stations are marked."
            )
        return plan
