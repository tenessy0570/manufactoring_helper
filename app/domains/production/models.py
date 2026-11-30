from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, computed_field, model_validator

from app.domains.manufacturing.models import CalculatorQuery
from app.domains.market.enums import OrderType
from app.domains.market.models import HubId

Money = Annotated[Decimal, Field(ge=0, le=10**18, decimal_places=2, allow_inf_nan=False)]
Kind = Literal["invention", "materials", "manufacturing", "income"]


class ProductionDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    units: int | None = Field(default=None, ge=1, le=10**9)
    actual_units: int | None = Field(default=None, ge=0, le=10**9)
    comment: str = Field(default="", max_length=2000)
    status: Literal["in_progress", "completed"] = "in_progress"


class ProductionCreate(ProductionDetails):
    type_id: int = Field(gt=0)


class EntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    amount: Money
    comment: str = Field(default="", max_length=2000)
    stage_id: UUID | None = None


class Entry(EntryInput):
    id: UUID
    created_at: datetime


class StageSettings(BaseModel):
    hub_id: HubId = "jita"
    material_order_type: OrderType = "sell"
    buy_broker_fee: Decimal = Decimal(0)
    facility_tax: Decimal = Decimal(0)
    system_cost_index: Decimal = Decimal(0)


class StageMaterial(BaseModel):
    type_id: PositiveInt
    name: str
    quantity_per_run: PositiveInt
    supplied_by: UUID | None = None
    buy_instead: bool = False


class StageSourceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["buy", "build"]


class StageDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manufacturing_runs: int = Field(ge=1, le=10**9)
    actual_units: int | None = Field(default=None, ge=0, le=10**9)
    status: Literal["in_progress", "completed"] = "in_progress"
    comment: str = Field(default="", max_length=2000)


class ProductionStage(StageDetails):
    id: UUID
    parent_id: UUID | None = None
    type_id: PositiveInt
    name: str
    units_per_run: PositiveInt
    required_units: int = Field(ge=1)
    materials: list[StageMaterial] = Field(default_factory=list)
    settings: StageSettings = Field(default_factory=StageSettings)
    estimated_materials: Decimal | None = None
    estimated_manufacturing: Decimal | None = None
    estimated_invention: Decimal | None = None
    requires_invention: bool | None = None


class CalculatorProductionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type_id: PositiveInt
    settings: CalculatorQuery


class StageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parent_id: UUID
    type_id: PositiveInt
    manufacturing_runs: int = Field(ge=1, le=10**9)


class Production(ProductionCreate):
    id: UUID
    user_id: UUID
    name: str
    created_at: datetime
    updated_at: datetime
    entries: list[Entry] = Field(default_factory=list)
    stages: list[ProductionStage] = Field(default_factory=list)
    chain_warnings: list[str] = Field(default_factory=list)
    estimate_settings: StageSettings | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def totals(self) -> dict[str, Decimal | None]:
        totals: dict[str, Decimal | None] = {}
        for kind in ("invention", "materials", "manufacturing", "income"):
            values = [entry.amount for entry in self.entries if entry.kind == kind]
            totals[kind] = sum(values, Decimal(0)) if values else None
        costs = sum(
            (totals[kind] or Decimal(0) for kind in ("invention", "materials", "manufacturing")),
            Decimal(0),
        )
        totals["cost"] = costs
        balance = (totals["income"] or Decimal(0)) - costs
        totals["balance"] = balance
        totals["margin"] = balance / costs * 100 if costs else None
        return totals


class BatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["invention", "materials", "manufacturing"]
    units: int | None = Field(default=None, ge=1, le=10**9)
    manufacturing_runs: int | None = Field(default=None, ge=1, le=10**9)
    hub_id: HubId = "jita"
    decryptor_id: PositiveInt | Literal["best"] | None = "best"
    stage_id: UUID | None = None

    @model_validator(mode="after")
    def validate_quantity(self) -> "BatchInput":
        if self.kind == "invention":
            if self.units is None or self.manufacturing_runs is not None:
                raise ValueError("Invention requires finished units, not manufacturing runs")
        elif (self.units is None) == (self.manufacturing_runs is None):
            raise ValueError("Provide finished units or manufacturing runs, not both")
        return self


class EstimateInput(BatchInput):
    material_order_type: OrderType = "sell"
    buy_broker_fee: Decimal = Field(default=Decimal(0), ge=0, le=100, allow_inf_nan=False)
    facility_tax: Decimal = Field(default=Decimal(0), ge=0, le=100, allow_inf_nan=False)
    system_cost_index: Decimal = Field(default=Decimal(0), ge=0, le=100, allow_inf_nan=False)


class DecryptorEstimate(BaseModel):
    decryptor_id: int | None
    name: str
    probability: Decimal
    runs_per_copy: int
    estimated_cost: Decimal | None
    is_best: bool


class Estimate(BaseModel):
    amount: Decimal
    description: str
    stale: bool = False
    complete_comparison: bool = True
    decryptor_options: list[DecryptorEstimate] = Field(default_factory=list)
    selected_decryptor_id: int | None = None


class PurchaseListInput(BatchInput):
    kind: Literal["invention", "materials"]


class PurchaseMaterial(BaseModel):
    type_id: int
    quantity: int


class ProductionPurchaseList(BaseModel):
    materials: list[PurchaseMaterial]
    description: str
    stale: bool = False
