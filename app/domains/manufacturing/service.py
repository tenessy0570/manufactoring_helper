from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from app.core.config import DEFAULT_REFRESH, RefreshPolicy
from app.core.repository import UnitOfWork
from app.domains.history.repository import HistoryRepository
from app.domains.invention.personalization import InventionPersonalizer
from app.domains.invention.repository import InventionRepository
from app.domains.manufacturing.demand import estimate_buy_demand
from app.domains.manufacturing.evaluation import evaluate_opportunities
from app.domains.manufacturing.gateway import IndustryGateway
from app.domains.manufacturing.loading import OpportunityDataLoader
from app.domains.manufacturing.models import (
    BatchCalculation,
    CalculatorPage,
    CalculatorQuery,
    ManufacturingQuery,
    OpportunityPage,
    RecipeState,
)
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.manufacturing.sourcing import MaterialSourcingService
from app.domains.market.enums import OrderSide


class ManufacturingSyncService:
    def __init__(
        self,
        repository: ManufacturingRepository,
        gateway: IndustryGateway,
        unit_of_work: UnitOfWork,
        ttl_seconds: int = DEFAULT_REFRESH.recipe_seconds,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repository, self._gateway, self._unit_of_work = repository, gateway, unit_of_work
        self._cache_ttl_seconds, self._clock = ttl_seconds, clock

    async def sync_if_stale(self, type_id: int) -> bool:
        now = self._clock()
        previous = (await self._repository.get_recipes([type_id])).get(type_id)
        if (
            previous is not None
            and previous.expires_at > now
            and (previous.recipe is None or previous.recipe.estimated_item_value is not None)
        ):
            return False
        recipe = await self._gateway.fetch(type_id)
        now = self._clock()
        state = RecipeState(
            type_id=type_id,
            recipe=recipe,
            synced_at=now,
            expires_at=now + timedelta(seconds=self._cache_ttl_seconds),
        )
        try:
            await self._repository.save(state)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return True


class ManufacturingService:
    def __init__(
        self,
        repository: ManufacturingRepository,
        history: HistoryRepository,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        invention: InventionRepository | None = None,
        sync: ManufacturingSyncService | None = None,
        refresh_policy: RefreshPolicy = DEFAULT_REFRESH,
        sourcing: MaterialSourcingService | None = None,
        personalizer: InventionPersonalizer | None = None,
    ) -> None:
        self._sourcing = sourcing
        self._personalizer = personalizer
        self._repository, self._history, self._clock = repository, history, clock
        self._invention = invention
        self._sync = sync
        self._refresh_policy = refresh_policy

    async def get_calculator_page(
        self, type_id: int, calculator_query: CalculatorQuery, *, user_id: UUID | None = None
    ) -> CalculatorPage:
        if self._sync is not None:
            await self._sync.sync_if_stale(type_id)
        query_field_names = {
            "hub_id",
            "material_hub_id",
            "material_order_type",
            "product_order_type",
            "sales_tax",
            "broker_fee",
            "buy_broker_fee",
            "sell_broker_fee",
            "facility_tax",
            "system_cost_index",
            "job_cost_per_run",
            "include_invention_cost",
            "buy_demand_tolerance_pct",
            "production_lines",
            "invention_slots",
            "include_invention_time",
            "include_copying_time",
            "days",
        }
        calculation_query = ManufacturingQuery(
            **calculator_query.model_dump(include=query_field_names), type_ids=[type_id], limit=1
        )
        opportunities_page = await self.get_opportunities(
            calculation_query, restrict_to_mass_production=False, user_id=user_id
        )
        calculator_page = CalculatorPage(**opportunities_page.model_dump())
        if not opportunities_page.items:
            return calculator_page
        opportunity = opportunities_page.items[0]
        manufacturing_runs = calculator_query.manufacturing_runs
        finished_units = opportunity.units * manufacturing_runs
        covered_units = finished_units
        gross_revenue: Decimal | None = opportunity.revenue_per_unit * finished_units
        if calculator_query.product_order_type == OrderSide.BUY.value:
            products = await self._repository.get_quotes(calculator_query.hub_id, [type_id])
            demand = estimate_buy_demand(
                products[type_id], opportunity, calculation_query, finished_units
            )
            covered_units = demand.units
            gross_revenue = demand.revenue if covered_units == finished_units else None
        sales_tax = (
            gross_revenue * calculator_query.sales_tax / 100 if gross_revenue is not None else None
        )
        sales_broker_fee = (
            gross_revenue * calculator_query.sell_broker_fee / 100
            if gross_revenue is not None
            and calculator_query.product_order_type == OrderSide.SELL.value
            else Decimal(0)
            if gross_revenue is not None
            else None
        )
        net_revenue = (
            gross_revenue - sales_tax - sales_broker_fee
            if gross_revenue is not None and sales_tax is not None and sales_broker_fee is not None
            else None
        )
        total_cost = opportunity.total_cost_per_unit * finished_units
        net_profit = net_revenue - total_cost if net_revenue is not None else None
        material_cost = opportunity.material_cost_per_unit * finished_units
        calculator_page.batch = BatchCalculation(
            runs=manufacturing_runs,
            units=finished_units,
            materials=[
                material.model_copy(
                    update={
                        "quantity": material.quantity * manufacturing_runs,
                        "cost": material.cost * manufacturing_runs,
                    }
                )
                for material in opportunity.materials
            ],
            material_cost=material_cost,
            base_job_cost=opportunity.base_job_cost_per_unit * finished_units,
            facility_tax=opportunity.facility_tax_per_unit * finished_units,
            system_cost=opportunity.system_cost_per_unit * finished_units,
            job_cost=opportunity.job_cost_per_unit * finished_units,
            invention_cost=opportunity.invention_cost_per_unit * finished_units,
            procurement_broker_fee=opportunity.procurement_broker_fee_per_unit * finished_units,
            total_cost=total_cost,
            gross_revenue=gross_revenue,
            sales_tax=sales_tax,
            sales_broker_fee=sales_broker_fee,
            net_revenue=net_revenue,
            profit=net_profit,
            margin_pct=net_profit / total_cost * 100
            if net_profit is not None and total_cost
            else None,
            covered_units=covered_units,
        )
        if calculator_query.build_materials_if_cheaper and self._sourcing is not None:
            plan = await self._sourcing.plan(type_id, calculator_query, user_id=user_id)
            if plan is None:
                calculator_page.sourcing_warning = (
                    "Material sourcing comparison unavailable; market purchase costs are shown."
                )
            if plan is not None and {node.type_id for node in plan.materials} != {
                material.type_id for material in calculator_page.batch.materials
            }:
                calculator_page.sourcing_warning = (
                    "Recipes changed during calculation; recalculate to compare material sourcing."
                )
                plan = None
            if plan is not None:
                batch = calculator_page.batch
                batch.total_cost += (
                    plan.material_cost
                    + plan.broker_fee
                    - batch.material_cost
                    - batch.procurement_broker_fee
                )
                batch.material_cost = plan.material_cost
                batch.procurement_broker_fee = plan.broker_fee
                batch.profit = (
                    batch.net_revenue - batch.total_cost if batch.net_revenue is not None else None
                )
                batch.margin_pct = (
                    batch.profit / batch.total_cost * 100
                    if batch.profit is not None and batch.total_cost
                    else None
                )
                batch.sourcing_plan = plan
                by_type = {node.type_id: node for node in plan.materials}
                batch.materials = [
                    material.model_copy(
                        update={
                            "cost": by_type[material.type_id].cost,
                            "price": by_type[material.type_id].cost / material.quantity,
                        }
                    )
                    for material in batch.materials
                ]
        batch = calculator_page.batch
        batch.manufacturing_seconds = opportunity.seconds * manufacturing_runs
        if batch.sourcing_plan is not None:
            batch.manufacturing_seconds += sum(
                (node.manufacturing_seconds for node in batch.sourcing_plan.materials), Decimal(0)
            )
        batch.duration_seconds = (
            Decimal(finished_units) * 86400 / opportunity.daily_production_units
            if opportunity.daily_production_units
            else opportunity.seconds * manufacturing_runs / calculator_query.production_lines
        )
        if batch.sourcing_plan:
            batch.duration_seconds += sum(
                (
                    node.manufacturing_seconds / calculator_query.production_lines
                    + node.preparation_seconds / calculator_query.invention_slots
                    for node in batch.sourcing_plan.materials
                ),
                Decimal(0),
            )
        if batch.profit is not None and batch.duration_seconds > 0:
            batch.profit_per_day = batch.profit * 86400 / batch.duration_seconds
        return calculator_page

    async def get_opportunities(
        self,
        opportunity_query: ManufacturingQuery,
        *,
        restrict_to_mass_production: bool = True,
        user_id: UUID | None = None,
    ) -> OpportunityPage:
        now = self._clock()
        opportunity_inputs = await OpportunityDataLoader(
            self._repository, self._history, self._invention
        ).load(opportunity_query, now, restrict_to_mass_production)
        if self._personalizer is not None and user_id is not None:
            opportunity_inputs.invention_results = await self._personalizer.personalize_requests(
                opportunity_inputs.invention_results, user_id
            )
        evaluation_result = evaluate_opportunities(
            opportunity_inputs, opportunity_query, now, self._refresh_policy
        )
        opportunities = evaluation_result.items
        ranking_field = {
            "profit_per_day": "rank_profit_per_day",
            "margin": "margin_pct",
            "profit": "profit_per_unit",
            "demand_profit": "profit_at_current_buy_price",
        }[opportunity_query.rank_by]
        opportunities.sort(
            key=lambda opportunity: (
                getattr(opportunity, ranking_field) is None,
                -(getattr(opportunity, ranking_field) or Decimal(0)),
                opportunity.type_id,
            )
        )
        return OpportunityPage(
            hub_id=opportunity_query.hub_id,
            material_hub_id=opportunity_query.material_hub_id or opportunity_query.hub_id,
            material_order_type=opportunity_query.material_order_type,
            product_order_type=opportunity_query.product_order_type,
            sales_tax=opportunity_query.sales_tax,
            broker_fee=opportunity_query.broker_fee,
            buy_broker_fee=opportunity_query.buy_broker_fee,
            sell_broker_fee=opportunity_query.sell_broker_fee,
            facility_tax=opportunity_query.facility_tax,
            system_cost_index=opportunity_query.system_cost_index,
            items=opportunities[
                opportunity_query.offset : opportunity_query.offset + opportunity_query.limit
            ],
            total=len(opportunities),
            missing_recipes=evaluation_result.missing_recipes,
            non_manufacturable=evaluation_result.non_manufacturable,
            missing_prices=evaluation_result.missing_prices,
            missing_job_costs=evaluation_result.missing_job_costs,
            missing_invention=evaluation_result.missing_invention,
            invention_unavailable=evaluation_result.invention_unavailable,
            limit=opportunity_query.limit,
            offset=opportunity_query.offset,
        )
