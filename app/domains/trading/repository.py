from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import Numeric, case, cast, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.catalog.tables import ItemTypeTable
from app.domains.history.tables import HistoryDayTable, HistoryStateTable
from app.domains.market.models import HUBS, BuyPriceLevel, MarketPrice
from app.domains.market.tables import MarketPriceTable, MarketStateTable
from app.domains.trading.models import (
    TradeCandidates,
    TradeInput,
    TradeMetadata,
    TradeTurnover,
    TradingQuery,
)
from app.domains.trading.tables import TradeMetadataTable


class TradingRepository(ABC):
    @abstractmethod
    async def get_turnover(
        self, query: TradingQuery, type_ids: list[int], now: datetime
    ) -> dict[tuple[int, int], TradeTurnover]: ...

    @abstractmethod
    async def get_trade_inputs(self, query: TradingQuery) -> list[TradeInput]: ...

    async def get_candidate_inputs(self, query: TradingQuery) -> TradeCandidates:
        items = await self.get_trade_inputs(query)
        return TradeCandidates(
            items=items,
            scanned=len(items),
            missing_metadata=len(
                {v.source.type_id for v in items if v.metadata_expires_at is None}
            ),
            missing_volume=len({v.source.type_id for v in items if v.volume_m3 is None}),
        )

    @abstractmethod
    async def get_market_type_ids(self) -> list[int]: ...

    @abstractmethod
    async def find_due_metadata_ids(self, now: datetime) -> list[int]: ...

    @abstractmethod
    async def get_metadata(self, type_id: int) -> TradeMetadata | None: ...

    @abstractmethod
    async def save_metadata(self, metadata: TradeMetadata) -> None: ...

    @abstractmethod
    async def get_snapshot_times(
        self, query: TradingQuery
    ) -> tuple[datetime | None, datetime | None]: ...


def ensure_utc(stamp: datetime | None) -> datetime | None:
    return stamp.replace(tzinfo=UTC) if stamp is not None and stamp.tzinfo is None else stamp


class SQLTradingRepository(TradingRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_candidate_inputs(self, query: TradingQuery) -> TradeCandidates:
        source = MarketPriceTable.__table__.alias("source")
        destination = MarketPriceTable.__table__.alias("destination")
        metadata = TradeMetadataTable.__table__
        catalogue = ItemTypeTable.__table__
        pairs = source.join(
            destination,
            (source.c.type_id == destination.c.type_id) & (source.c.hub_id != destination.c.hub_id),
        )
        pairs = pairs.outerjoin(metadata, metadata.c.type_id == source.c.type_id).outerjoin(
            catalogue, catalogue.c.type_id == source.c.type_id
        )
        conditions = []
        if query.source_hub is not None:
            conditions.append(source.c.hub_id == query.source_hub)
        if query.destination_hub is not None:
            conditions.append(destination.c.hub_id == query.destination_hub)
        hubs = [hub.hub_id for hub in HUBS]
        conditions.extend([source.c.hub_id.in_(hubs), destination.c.hub_id.in_(hubs)])
        # Count possible directions per item without materializing the full cross-hub join.
        count_prices = MarketPriceTable.__table__
        source_allowed = count_prices.c.hub_id.in_([query.source_hub] if query.source_hub else hubs)
        destination_allowed = count_prices.c.hub_id.in_(
            [query.destination_hub] if query.destination_hub else hubs
        )
        hub_counts = (
            select(
                count_prices.c.type_id,
                func.count().filter(source_allowed).label("sources"),
                func.count().filter(destination_allowed).label("destinations"),
                func.count().filter(source_allowed & destination_allowed).label("overlap"),
            )
            .where(count_prices.c.hub_id.in_(hubs))
            .group_by(count_prices.c.type_id)
            .subquery()
        )
        pair_count = hub_counts.c.sources * hub_counts.c.destinations - hub_counts.c.overlap
        stats = (
            await self._session.execute(
                select(
                    func.coalesce(func.sum(pair_count), 0),
                    func.coalesce(
                        func.sum(
                            case(((pair_count > 0) & metadata.c.expires_at.is_(None), 1), else_=0)
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(((pair_count > 0) & metadata.c.volume_m3.is_(None), 1), else_=0)
                        ),
                        0,
                    ),
                ).select_from(
                    hub_counts.outerjoin(metadata, metadata.c.type_id == hub_counts.c.type_id)
                )
            )
        ).one()
        purchase = source.c.sell_price if query.purchase_side == "sell" else source.c.buy_price
        sale = destination.c.buy_price if query.sale_side == "buy" else destination.c.sell_price
        cost = purchase * (
            Decimal(1)
            + (query.buy_broker_fee / 100 if query.purchase_side == "buy" else Decimal(0))
        )
        sale_rate = query.sales_tax + (
            query.sell_broker_fee if query.sale_side == "sell" else Decimal(0)
        )
        profit = sale * (Decimal(1) - sale_rate / 100) - cost
        # Necessary conditions only; exact depth execution and final filters stay in calculation.
        statement = (
            select(
                source.c.type_id,
                source.c.hub_id.label("source_hub"),
                destination.c.hub_id.label("destination_hub"),
                func.coalesce(metadata.c.name, catalogue.c.name).label("name"),
                metadata.c.volume_m3,
                metadata.c.expires_at,
            )
            .select_from(pairs)
            .where(*conditions, cost > 0, profit > 0)
            .order_by(source.c.type_id, source.c.hub_id, destination.c.hub_id)
        )
        rows = (await self._session.execute(statement)).mappings().all()
        # Dense results make sparse key lookups more expensive than a sequential hub read.
        if len(rows) * 4 > stats[0]:
            return await TradingRepository.get_candidate_inputs(self, query)
        keys = sorted(
            {
                (row[side], row["type_id"])
                for row in rows
                for side in ("source_hub", "destination_hub")
            }
        )
        quotes: dict[tuple[str, int], MarketPrice] = {}
        columns = [
            column
            for column in MarketPriceTable.__table__.c
            if column.key not in {"buy_levels", "sell_levels"}
        ]
        if query.purchase_side == "sell":
            columns.append(MarketPriceTable.__table__.c.sell_levels)
        if query.sale_side == "buy":
            columns.append(MarketPriceTable.__table__.c.buy_levels)
        for offset in range(0, len(keys), 1000):
            prices = await self._session.execute(
                select(*columns).where(
                    tuple_(MarketPriceTable.hub_id, MarketPriceTable.type_id).in_(
                        keys[offset : offset + 1000]
                    )
                )
            )
            for row in prices.mappings():
                quote = MarketPrice.model_validate(dict(row))
                quotes[quote.hub_id, quote.type_id] = quote
        items = [
            TradeInput(
                source=quotes[row["source_hub"], row["type_id"]],
                destination=quotes[row["destination_hub"], row["type_id"]],
                name=row["name"],
                volume_m3=row["volume_m3"],
                metadata_expires_at=ensure_utc(row["expires_at"]),
            )
            for row in rows
        ]
        return TradeCandidates(
            items=items, scanned=stats[0], missing_metadata=stats[1], missing_volume=stats[2]
        )

    async def get_trade_inputs(self, query: TradingQuery) -> list[TradeInput]:
        hubs = (
            [query.source_hub, query.destination_hub]
            if query.source_hub and query.destination_hub
            else [hub.hub_id for hub in HUBS]
        )
        # Core columns avoid ORM identity-map population and attribute instrumentation.
        statement = (
            select(
                *(
                    column
                    for column in MarketPriceTable.__table__.c
                    if column.key not in {"buy_levels", "sell_levels"}
                ),
                func.coalesce(TradeMetadataTable.name, ItemTypeTable.name).label("item_name"),
                TradeMetadataTable.volume_m3.label("item_volume"),
                TradeMetadataTable.expires_at.label("metadata_expiry"),
            )
            .select_from(MarketPriceTable)
            .outerjoin(TradeMetadataTable, TradeMetadataTable.type_id == MarketPriceTable.type_id)
            .outerjoin(ItemTypeTable, ItemTypeTable.type_id == MarketPriceTable.type_id)
            .where(MarketPriceTable.hub_id.in_(hubs))
            .order_by(MarketPriceTable.type_id, MarketPriceTable.hub_id)
        )
        prices: dict[int, list[MarketPrice]] = {}
        details: dict[int, tuple[str | None, Decimal | None, datetime | None]] = {}
        for row in (await self._session.execute(statement)).mappings():
            quote = MarketPrice.model_validate(dict(row))
            prices.setdefault(quote.type_id, []).append(quote)
            details[quote.type_id] = (
                row["item_name"],
                row["item_volume"],
                ensure_utc(row["metadata_expiry"]),
            )
        results = []
        depth_keys: set[tuple[str, int]] = set()
        for type_id, quotes in prices.items():
            item_name, item_volume, metadata_expiry = details[type_id]
            for source in quotes:
                if query.source_hub is not None and source.hub_id != query.source_hub:
                    continue
                for destination in quotes:
                    if source.hub_id == destination.hub_id:
                        continue
                    if (
                        query.destination_hub is not None
                        and destination.hub_id != query.destination_hub
                    ):
                        continue
                    purchase = (
                        source.sell_price if query.purchase_side == "sell" else source.buy_price
                    )
                    sale = (
                        destination.buy_price
                        if query.sale_side == "buy"
                        else destination.sell_price
                    )
                    if purchase is not None and sale is not None:
                        cost = purchase * (
                            1 + (query.buy_broker_fee / 100 if query.purchase_side == "buy" else 0)
                        )
                        sale_rate = query.sales_tax + (
                            query.sell_broker_fee if query.sale_side == "sell" else 0
                        )
                        if cost > 0 and sale * (1 - sale_rate / 100) > cost:
                            if query.purchase_side == "sell":
                                depth_keys.add((source.hub_id, type_id))
                            if query.sale_side == "buy":
                                depth_keys.add((destination.hub_id, type_id))
                    results.append(
                        TradeInput(
                            source=source,
                            destination=destination,
                            name=item_name,
                            volume_m3=item_volume,
                            metadata_expires_at=metadata_expiry,
                        )
                    )
        # Fetch expensive depth JSON only for quotes participating in potentially profitable trades.
        quotes_by_key = {
            (quote.hub_id, quote.type_id): quote for quotes in prices.values() for quote in quotes
        }
        keys = sorted(depth_keys)
        for offset in range(0, len(keys), 1000):
            columns = [MarketPriceTable.hub_id, MarketPriceTable.type_id]
            if query.purchase_side == "sell":
                columns.append(MarketPriceTable.sell_levels)
            if query.sale_side == "buy":
                columns.append(MarketPriceTable.buy_levels)
            depth = await self._session.execute(
                select(*columns).where(
                    tuple_(MarketPriceTable.hub_id, MarketPriceTable.type_id).in_(
                        keys[offset : offset + 1000]
                    )
                )
            )
            for row in depth.mappings():
                quote = quotes_by_key[row["hub_id"], row["type_id"]]
                for side in ("buy_levels", "sell_levels"):
                    if side in row:
                        levels = row[side]
                        setattr(
                            quote,
                            side,
                            None
                            if levels is None
                            else [BuyPriceLevel.model_validate(level) for level in levels],
                        )
        return results

    async def get_turnover(
        self, query: TradingQuery, type_ids: list[int], now: datetime
    ) -> dict[tuple[int, int], TradeTurnover]:
        if not type_ids:
            return {}
        regions = [
            hub.region_id
            for hub in HUBS
            if query.destination_hub is None or hub.hub_id == query.destination_hub
        ]
        history, states = HistoryDayTable, HistoryStateTable
        totals = (
            select(
                history.region_id,
                history.type_id,
                cast(
                    func.sum(history.average * history.volume) / Decimal(query.history_days),
                    Numeric(38, 8),
                ).label("daily_isk_volume"),
            )
            .where(
                history.region_id.in_(regions),
                history.type_id.in_(type_ids),
                history.date >= now.date() - timedelta(days=query.history_days),
                history.date < now.date(),
            )
            .group_by(history.region_id, history.type_id)
            .subquery()
        )
        statement = (
            select(
                states.region_id,
                states.type_id,
                states.synced_at,
                func.coalesce(totals.c.daily_isk_volume, 0).label("daily_isk_volume"),
            )
            .outerjoin(
                totals,
                (totals.c.region_id == states.region_id) & (totals.c.type_id == states.type_id),
            )
            .where(states.region_id.in_(regions), states.type_id.in_(type_ids))
        )
        result = {
            (region, type_id): TradeTurnover(
                type_id=type_id,
                region_id=region,
                daily_isk_volume=volume,
                updated_at=ensure_utc(stamp),
            )
            for region, type_id, stamp, volume in (await self._session.execute(statement)).all()
        }
        if query.price_spikes_only:
            baseline_statement = select(history.region_id, history.type_id, history.average).where(
                history.region_id.in_(regions),
                history.type_id.in_(type_ids),
                history.date >= now.date() - timedelta(days=7),
                history.date < now.date(),
                history.average > 0,
                history.volume > 0,
            )
            prices: dict[tuple[int, int], list[Decimal]] = {}
            for region, type_id, average in (await self._session.execute(baseline_statement)).all():
                prices.setdefault((region, type_id), []).append(average)
            for key, values in prices.items():
                if key in result:
                    result[key].median_price = median(values)
                    result[key].baseline_days = len(values)
        return result

    async def get_market_type_ids(self) -> list[int]:
        return list(
            await self._session.scalars(
                select(MarketPriceTable.type_id).distinct().order_by(MarketPriceTable.type_id)
            )
        )

    async def find_due_metadata_ids(self, now: datetime) -> list[int]:
        statement = (
            select(MarketPriceTable.type_id)
            .distinct()
            .outerjoin(TradeMetadataTable, TradeMetadataTable.type_id == MarketPriceTable.type_id)
            .where((TradeMetadataTable.type_id.is_(None)) | (TradeMetadataTable.expires_at <= now))
            .order_by(MarketPriceTable.type_id)
        )
        return list(await self._session.scalars(statement))

    async def get_metadata(self, type_id: int) -> TradeMetadata | None:
        row = await self._session.get(TradeMetadataTable, type_id)
        if row is None:
            return None
        return TradeMetadata(
            type_id=row.type_id,
            name=row.name,
            volume_m3=row.volume_m3,
            updated_at=ensure_utc(row.updated_at),
            expires_at=ensure_utc(row.expires_at),
        )

    async def save_metadata(self, metadata: TradeMetadata) -> None:
        await self._session.merge(TradeMetadataTable(**metadata.model_dump()))
        await self._session.flush()

    async def get_snapshot_times(
        self, query: TradingQuery
    ) -> tuple[datetime | None, datetime | None]:
        rows = dict(
            (
                await self._session.execute(
                    select(MarketStateTable.hub_id, MarketStateTable.synced_at)
                )
            ).all()
        )
        sources = [
            hub.hub_id
            for hub in HUBS
            if (query.source_hub is None or hub.hub_id == query.source_hub)
            and hub.hub_id != query.destination_hub
        ]
        destinations = [
            hub.hub_id
            for hub in HUBS
            if (query.destination_hub is None or hub.hub_id == query.destination_hub)
            and hub.hub_id != query.source_hub
        ]

        def get_oldest_snapshot_time(hubs: Sequence[str]) -> datetime | None:
            if any(hub not in rows for hub in hubs):
                return None
            return ensure_utc(min(rows[hub] for hub in hubs)) if hubs else None

        return get_oldest_snapshot_time(sources), get_oldest_snapshot_time(destinations)
