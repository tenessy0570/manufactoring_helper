from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.domains.local_supply.enums import FWFaction, SupplyPriceBasis
from app.domains.market.models import HubId


class SupplyOptions(BaseModel):
    fw_faction: FWFaction = FWFaction.AMARR
    source_hub: HubId = "amarr"
    scenario_markup_pct: Decimal = Field(default=Decimal(20), ge=0, le=500, allow_inf_nan=False)
    sales_tax_pct: Decimal = Field(default=Decimal(0), ge=0, le=100, allow_inf_nan=False)
    haul_per_unit: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    trial_units: int = Field(default=5, ge=1, le=1000)


class SupplyQuery(SupplyOptions):
    system_name: str = Field(min_length=2, max_length=100)


class ActiveSystem(BaseModel):
    system_id: int
    name: str
    ship_kills: int
    faction: str = ""


class SystemDetails(BaseModel):
    system_id: int
    name: str
    security: float
    region_id: int
    station_ids: list[int]
    station_names: dict[int, str] = {}


class LostItem(BaseModel):
    type_id: int = Field(validation_alias=AliasChoices("item_type_id", "type_id"))
    quantity_destroyed: int = 0
    quantity_dropped: int = 0
    flag: int = 0


class Victim(BaseModel):
    ship_type_id: int
    character_id: int | None = None
    items: list[LostItem] = []


class Killmail(BaseModel):
    killmail_id: int
    killmail_time: datetime
    solar_system_id: int
    victim: Victim


class KillMetadata(BaseModel):
    hash: str
    npc: bool | None = None


class LossReference(BaseModel):
    killmail_id: int
    zkb: KillMetadata
    killmail: Killmail | None = None


class LocalOrder(BaseModel):
    location_id: int
    price: Decimal
    volume_remain: int
    is_buy_order: bool = False


class MarketStock(BaseModel):
    orders: list[LocalOrder]
    complete: bool


class SupplyItem(BaseModel):
    type_id: int
    name: str
    losses: int
    destroyed: int
    dropped: int
    pilots: int
    days: int
    evidence_ids: list[int] = []
    local_stock: int | None = None
    local_price: Decimal | None = None
    local_orders: int | None = None
    market_complete: bool = False
    market_absent: bool = False
    source_price: Decimal | None = None
    source_stale: bool = False
    markup_pct: Decimal | None = None
    sale_price: Decimal | None = None
    price_basis: SupplyPriceBasis = SupplyPriceBasis.SCENARIO
    profit_per_unit: Decimal | None = None
    trial_investment: Decimal | None = None
    trial_profit: Decimal | None = None
    station_name: str | None = None
    station_id: int | None = None


class SupplyReport(BaseModel):
    system: SystemDetails
    checked_at: datetime
    references: int
    inspected: int
    failed_killmails: int
    inspected_small_ships: int = 0
    source_hub: HubId = "amarr"
    items: list[SupplyItem]
    warnings: list[str]


class SupplyCargoRequest(SupplyOptions):
    model_config = ConfigDict(extra="forbid")
    systems: list[Annotated[str, Field(min_length=2, max_length=100)]] = Field(
        min_length=1, max_length=5
    )
    capacity_m3: Decimal = Field(gt=0, le=Decimal("1000000000"), allow_inf_nan=False)
    budget: Decimal = Field(gt=0, le=Decimal("1000000000000000"), allow_inf_nan=False)
    min_pilots: int = Field(default=2, ge=0, le=10000)
    min_days: int = Field(default=1, ge=0, le=7)
    absent_only: bool = False


class SupplyCargoLine(BaseModel):
    type_id: int
    name: str
    system_id: int
    system_name: str
    station_id: int
    station_name: str
    station_estimated: bool = False
    quantity: int
    volume_m3: Decimal
    investment: Decimal
    net_sales: Decimal
    profit: Decimal
    price_basis: SupplyPriceBasis
    sale_price: Decimal


class SupplyCargoPlan(BaseModel):
    source_hub: HubId
    capacity_m3: Decimal
    budget: Decimal
    used_m3: Decimal = Decimal(0)
    investment: Decimal = Decimal(0)
    net_sales: Decimal = Decimal(0)
    profit: Decimal = Decimal(0)
    lines: list[SupplyCargoLine] = []
    warnings: list[str] = []
    buy_list: str = ""
    optimal: bool = False
