from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from app.contracts.opportunities import OpportunitySettings
from app.domains.history.models import LiquidityItem
from app.domains.invention.models import InventionRequest, InventionSettings
from app.domains.market.enums import OrderType
from app.domains.market.models import HubId, MarketPrice


class Material(BaseModel):
    type_id: int = Field(gt=0)
    quantity: int = Field(gt=0)


class Recipe(BaseModel):
    type_id: int
    blueprint_id: int
    units: int = Field(gt=0)
    seconds: Decimal = Field(gt=0, allow_inf_nan=False)
    job_cost: Decimal = Field(ge=0, allow_inf_nan=False)
    estimated_item_value: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    materials: list[Material] = Field(min_length=1)


class RecipeState(BaseModel):
    type_id: int
    recipe: Recipe | None
    synced_at: datetime
    expires_at: datetime


class ManufacturingQuery(OpportunitySettings):
    pass


class MaterialCost(BaseModel):
    type_id: int
    quantity: int
    price: Decimal
    cost: Decimal
    volume_at_price: int


class ProfitCalculation(BaseModel):
    units: int
    seconds: Decimal
    materials: list[MaterialCost]
    material_cost_per_unit: Decimal
    job_cost_per_unit: Decimal
    base_job_cost_per_unit: Decimal = Decimal(0)
    facility_tax_per_unit: Decimal = Decimal(0)
    system_cost_per_unit: Decimal = Decimal(0)
    estimated_item_value_per_unit: Decimal | None = None
    invention_cost_per_unit: Decimal
    procurement_broker_fee_per_unit: Decimal
    sales_tax_per_unit: Decimal
    sales_broker_fee_per_unit: Decimal
    total_cost_per_unit: Decimal
    revenue_per_unit: Decimal
    profit_per_unit: Decimal
    margin_pct: Decimal
    profit_per_day: Decimal


class Opportunity(ProfitCalculation):
    price_change_pct: Decimal | None = None
    historical_median_price: Decimal | None = None
    bpc_manufacturing_seconds: Decimal | None = None
    bpc_manufacturing_runs: int | None = None
    demand_duration_seconds: Decimal | None = None
    daily_production_units: Decimal | None = None
    daily_volume_share_pct: Decimal | None = None
    type_id: int
    name: str
    blueprint_id: int
    meta_group_id: int | None
    invention_included: bool = False
    invention_required: bool | None
    invention_status: Literal[
        "stale",
        "not_requested",
        "not_required",
        "time_pending",
        "unknown_meta_group",
        "pending",
        "ready",
        "missing_prices",
        "unsupported",
        "error",
    ] = "not_requested"
    invention_decryptor: str | None = None
    invention_pricing_complete: bool | None = None
    recipe_synced_at: datetime
    daily_isk_volume: Decimal | None
    daily_units: Decimal | None
    product_volume_at_price: int
    product_order_count: int | None
    orders_at_price: int | None
    full_runs_at_buy_price: int | None
    production_limit_units: int | None
    profit_at_current_buy_price: Decimal | None
    demand_limited_profit_per_day: Decimal | None
    continuous_profit_per_day: Decimal | None = None
    schedule_efficiency_pct: Decimal | None = None
    rank_profit_per_day: Decimal
    buy_demand_volume: int | None = None
    buy_demand_min_price: Decimal | None = None
    buy_demand_average_price: Decimal | None = None
    buy_demand_depth_available: bool | None = None
    demand_warnings: list[str] = Field(default_factory=list)
    stale: bool
    fresh_until: datetime | None = None
    freshness_deadlines: dict[str, datetime] = Field(default_factory=dict)


class OpportunityPage(BaseModel):
    hub_id: HubId
    material_hub_id: HubId
    material_order_type: OrderType
    product_order_type: OrderType
    efficiency_basis: str = "base materials and production time; no ME/TE bonuses"
    sales_tax: Decimal
    broker_fee: Decimal
    buy_broker_fee: Decimal = Decimal(0)
    sell_broker_fee: Decimal = Decimal(0)
    facility_tax: Decimal = Decimal(0)
    system_cost_index: Decimal = Decimal(0)
    margin_basis: str = "material_cost"
    job_cost_basis: str = "EVE Ref base/SCC charge plus EIV-based facility tax and system cost"
    items: list[Opportunity]
    total: int
    missing_recipes: int
    non_manufacturable: int
    missing_prices: int
    missing_job_costs: int = 0
    missing_invention: int = 0
    invention_unavailable: dict[int, str] = Field(default_factory=dict)
    limit: int
    offset: int


class CalculationInput(BaseModel):
    recipe: Recipe
    quotes: dict[int, MarketPrice]
    product_quote: MarketPrice
    invention_cost_per_unit: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)


class BuyDemandEstimate(BaseModel):
    revenue: Decimal = Decimal(0)
    volume: int
    order_count: int | None
    full_runs: int
    units: int
    profit: Decimal
    daily_profit: Decimal
    min_price: Decimal | None
    average_price: Decimal | None
    depth_available: bool


class CalculatorQuery(ManufacturingQuery):
    build_materials_if_cheaper: bool = False
    manufacturing_runs: int = Field(default=1, ge=1, le=1_000_000_000)


class MaterialSource(StrEnum):
    BUY = "buy"
    BUILD = "build"


class SourcingDecision(BaseModel):
    type_id: int
    quantity: int
    source: MaterialSource
    cost: Decimal
    broker_fee: Decimal = Decimal(0)
    purchase_cost: Decimal | None = None
    manufacturing_runs: int = 0
    produced_units: int = 0
    job_cost: Decimal = Decimal(0)
    invention_cost: Decimal = Decimal(0)
    preparation_seconds: Decimal = Decimal(0)
    manufacturing_seconds: Decimal = Decimal(0)
    children: list["SourcingDecision"] = Field(default_factory=list)


class SourcingPlan(BaseModel):
    materials: list[SourcingDecision]
    warnings: list[str] = Field(default_factory=list)
    complete: bool = True
    material_cost: Decimal
    broker_fee: Decimal
    market_cost: Decimal
    savings: Decimal


class BatchCalculation(BaseModel):
    duration_seconds: Decimal = Decimal(0)
    preparation_seconds: Decimal = Decimal(0)
    manufacturing_seconds: Decimal = Decimal(0)
    profit_per_day: Decimal | None = None
    sourcing_plan: SourcingPlan | None = None
    runs: int
    units: int
    materials: list[MaterialCost]
    material_cost: Decimal
    base_job_cost: Decimal
    facility_tax: Decimal
    system_cost: Decimal
    job_cost: Decimal
    invention_cost: Decimal
    procurement_broker_fee: Decimal
    total_cost: Decimal
    gross_revenue: Decimal | None
    sales_tax: Decimal | None
    sales_broker_fee: Decimal | None
    net_revenue: Decimal | None
    profit: Decimal | None
    margin_pct: Decimal | None
    covered_units: int


class CalculatorPage(OpportunityPage):
    sourcing_warning: str | None = None
    batch: BatchCalculation | None = None


class OpportunityInputs(BaseModel):
    median_prices: dict[int, Decimal] = Field(default_factory=dict)
    candidates: list[LiquidityItem]
    recipes: dict[int, RecipeState]
    quotes: dict[int, MarketPrice]
    products: dict[int, MarketPrice]
    invention_settings: dict[int, InventionSettings]
    invention_results: dict[str, InventionRequest]


class OpportunityTiming(BaseModel):
    daily_production_units: Decimal
    daily_profit: Decimal
    demand_daily_profit: Decimal | None
    duration_seconds: Decimal | None


class OpportunityEvaluation(BaseModel):
    items: list[Opportunity]
    missing_recipes: int
    non_manufacturable: int
    missing_prices: int
    missing_job_costs: int
    missing_invention: int
    invention_unavailable: dict[int, str]
