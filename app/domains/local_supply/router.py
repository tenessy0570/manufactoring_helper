from typing import Annotated

from dishka.integrations.fastapi import DishkaRoute, FromDishka
from fastapi import APIRouter, Query

from app.domains.local_supply.cargo import SupplyCargoService
from app.domains.local_supply.enums import FWFaction
from app.domains.local_supply.gateway import SupplyGateway
from app.domains.local_supply.models import (
    ActiveSystem,
    SupplyCargoPlan,
    SupplyCargoRequest,
    SupplyQuery,
    SupplyReport,
)
from app.domains.local_supply.service import LocalSupplyService

router = APIRouter(prefix="/api/v1/local-supply", tags=["local supply"], route_class=DishkaRoute)


@router.get("/systems")
async def find_active_systems(
    gateway: FromDishka[SupplyGateway], faction: FWFaction = FWFaction.AMARR
) -> list[ActiveSystem]:
    return await gateway.find_active_systems(faction)


@router.get("/report")
async def get_supply_report(
    service: FromDishka[LocalSupplyService], query: Annotated[SupplyQuery, Query()]
) -> SupplyReport:
    return await service.analyze(query)


@router.post("/cargo")
async def build_supply_cargo(
    service: FromDishka[SupplyCargoService], query: SupplyCargoRequest
) -> SupplyCargoPlan:
    return await service.build_plan(query)
