from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from app.core.application_errors import ErrorKind
from app.domains.catalog.names import ItemNameService
from app.domains.catalog.technology import ComponentTechnologyService
from app.domains.manufacturing.models import CalculatorQuery, MaterialSource, SourcingDecision
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.manufacturing.service import ManufacturingService, ManufacturingSyncService
from app.domains.production.errors import ProductionError
from app.domains.production.models import (
    CalculatorProductionInput,
    Production,
    ProductionStage,
    StageCreate,
    StageDetails,
    StageMaterial,
    StageSettings,
)
from app.domains.production.service import ProductionService, get_production_stage


class ProductionChainService:
    """Snapshot a sourcing plan; only confirmed ledger entries affect actual costs."""

    def __init__(
        self,
        productions: ProductionService,
        calculator: ManufacturingService,
        recipes: ManufacturingRepository,
        sync: ManufacturingSyncService,
        names: ItemNameService,
        technology: ComponentTechnologyService,
    ) -> None:
        self._productions, self._calculator = productions, calculator
        self._recipes, self._sync, self._names = recipes, sync, names
        self._technology = technology

    async def create_from_calculator(
        self, user_id: UUID, data: CalculatorProductionInput
    ) -> Production:
        stages, warnings = await self.build_stages(data.type_id, data.settings, user_id=user_id)
        root = stages[0]
        if root.required_units > 10**9:
            raise ProductionError(
                ErrorKind.INVALID_INPUT, "Batch exceeds one billion finished units"
            )
        now = datetime.now(UTC)
        return await self._productions.persist(
            Production(
                id=uuid4(),
                user_id=user_id,
                type_id=root.type_id,
                name=root.name,
                units=root.required_units,
                created_at=now,
                updated_at=now,
                stages=stages,
                chain_warnings=warnings,
                estimate_settings=root.settings.model_copy(),
            )
        )

    async def initialise_chain(
        self, user_id: UUID, production_id: UUID, settings: CalculatorQuery
    ) -> Production:
        production = await self._productions.get(user_id, production_id)
        if production.stages:
            raise ProductionError(ErrorKind.CONFLICT, "This production already has a chain")
        stages, warnings = await self.build_stages(production.type_id, settings, user_id=user_id)
        production = await self._productions.get(user_id, production_id, lock=True)
        if production.stages:
            raise ProductionError(ErrorKind.CONFLICT, "This production already has a chain")
        production.stages, production.chain_warnings = stages, warnings
        stages[0].actual_units = production.actual_units
        if production.units is not None:
            stages[0].required_units = production.units
        return await self._productions.persist(production)

    async def build_stages(
        self, type_id: int, settings: CalculatorQuery, *, user_id: UUID | None = None
    ) -> tuple[list[ProductionStage], list[str]]:
        query = settings.model_copy(update={"build_materials_if_cheaper": True})
        page = await self._calculator.get_calculator_page(type_id, query, user_id=user_id)
        batch = page.batch
        if batch is None or batch.sourcing_plan is None or not page.items:
            raise ProductionError(
                ErrorKind.CONFLICT,
                "Calculate a material plan first. Check recipes, prices and invention data.",
            )
        plan = batch.sourcing_plan
        nodes: list[SourcingDecision] = []

        def collect(node: SourcingDecision) -> None:
            nodes.append(node)
            for child in node.children:
                collect(child)

        for node in plan.materials:
            collect(node)
        names = (
            await self._names.resolve(list({type_id, *(node.type_id for node in nodes)}))
        ).names
        technology = {}
        for product_id in {
            type_id,
            *(node.type_id for node in nodes if node.source == MaterialSource.BUILD),
        }:
            try:
                group = await self._technology.get_meta_group_id(product_id)
                technology[product_id] = None if group is None else group == 2
            except Exception:
                technology[product_id] = None
        stage_settings = StageSettings(
            hub_id=query.material_hub_id or query.hub_id,
            material_order_type=query.material_order_type,
            buy_broker_fee=query.buy_broker_fee,
            facility_tax=query.facility_tax,
            system_cost_index=query.system_cost_index,
        )
        stages: list[ProductionStage] = []

        def add_stage(
            product_id: int,
            runs: int,
            produced: int,
            required: int,
            materials: list[SourcingDecision],
            job_cost: Decimal,
            invention_cost: Decimal,
            parent_id: UUID | None,
        ) -> ProductionStage:
            if runs > 10**9:
                raise ProductionError(ErrorKind.INVALID_INPUT, "Too many runs in a component stage")
            stage = ProductionStage(
                id=uuid4(),
                parent_id=parent_id,
                type_id=product_id,
                name=names.get(product_id, f"Item {product_id}"),
                manufacturing_runs=runs,
                units_per_run=produced // runs,
                required_units=required,
                settings=stage_settings.model_copy(),
                estimated_materials=sum(
                    (
                        node.cost + node.broker_fee
                        for node in materials
                        if node.source == MaterialSource.BUY
                    ),
                    Decimal(0),
                ),
                estimated_manufacturing=job_cost,
                estimated_invention=invention_cost,
                requires_invention=technology[product_id],
            )
            stages.append(stage)
            for node in materials:
                linked = None
                if node.source == MaterialSource.BUILD:
                    child = add_stage(
                        node.type_id,
                        node.manufacturing_runs,
                        node.produced_units,
                        node.quantity,
                        node.children,
                        node.job_cost,
                        node.invention_cost,
                        stage.id,
                    )
                    linked = child.id
                stage.materials.append(
                    StageMaterial(
                        type_id=node.type_id,
                        name=names.get(node.type_id, f"Item {node.type_id}"),
                        quantity_per_run=node.quantity // runs,
                        supplied_by=linked,
                    )
                )
            return stage

        add_stage(
            type_id,
            batch.runs,
            batch.units,
            batch.units,
            plan.materials,
            batch.job_cost,
            batch.invention_cost,
            None,
        )
        return stages, plan.warnings

    async def update_stage(
        self, user_id: UUID, production_id: UUID, stage_id: UUID, data: StageDetails
    ) -> Production:
        production = await self._productions.get(user_id, production_id, lock=True)
        stage = get_production_stage(production, stage_id)
        assert stage is not None
        if stage.manufacturing_runs != data.manufacturing_runs:
            stage.estimated_materials = stage.estimated_manufacturing = (
                stage.estimated_invention
            ) = None
            for material in stage.materials:
                if material.supplied_by:
                    child = get_production_stage(production, material.supplied_by)
                    assert child is not None
                    child.required_units = material.quantity_per_run * data.manufacturing_runs
        for field, value in data.model_dump().items():
            setattr(stage, field, value)
        if stage.parent_id is None:
            production.actual_units = stage.actual_units
        return await self._productions.persist(production)

    async def add_stage(self, user_id: UUID, production_id: UUID, data: StageCreate) -> Production:
        await self._productions.get(user_id, production_id)
        await self._sync.sync_if_stale(data.type_id)
        state = (await self._recipes.get_recipes([data.type_id])).get(data.type_id)
        if state is None or state.recipe is None:
            raise ProductionError(ErrorKind.CONFLICT, "No manufacturing recipe for this input")
        recipe = state.recipe
        try:
            group = await self._technology.get_meta_group_id(data.type_id)
        except Exception:
            group = None
        names = (
            await self._names.resolve([data.type_id, *(m.type_id for m in recipe.materials)])
        ).names
        production = await self._productions.get(user_id, production_id, lock=True)
        parent = get_production_stage(production, data.parent_id)
        assert parent is not None
        material = next((m for m in parent.materials if m.type_id == data.type_id), None)
        if material is None or material.supplied_by is not None:
            raise ProductionError(
                ErrorKind.CONFLICT, "Choose an input currently bought for this stage"
            )
        ancestor = parent
        while True:
            if ancestor.type_id == data.type_id:
                raise ProductionError(
                    ErrorKind.INVALID_INPUT, "Production chain would contain a cycle"
                )
            if ancestor.parent_id is None:
                break
            next_ancestor = get_production_stage(production, ancestor.parent_id)
            assert next_ancestor is not None
            ancestor = next_ancestor
        if len(production.stages) >= 500:
            raise ProductionError(ErrorKind.INVALID_INPUT, "Production chain is too large")
        stage = ProductionStage(
            id=uuid4(),
            parent_id=parent.id,
            type_id=data.type_id,
            name=names.get(data.type_id, material.name),
            manufacturing_runs=data.manufacturing_runs,
            units_per_run=recipe.units,
            required_units=material.quantity_per_run * parent.manufacturing_runs,
            settings=parent.settings.model_copy(),
            requires_invention=None if group is None else group == 2,
            materials=[
                StageMaterial(
                    type_id=m.type_id,
                    name=names.get(m.type_id, f"Item {m.type_id}"),
                    quantity_per_run=m.quantity,
                )
                for m in recipe.materials
            ],
        )
        material.supplied_by = stage.id
        material.buy_instead = False
        parent.estimated_materials = None
        production.stages.append(stage)
        return await self._productions.persist(production)

    async def delete_stage(self, user_id: UUID, production_id: UUID, stage_id: UUID) -> Production:
        production = await self._productions.get(user_id, production_id, lock=True)
        stage = get_production_stage(production, stage_id)
        assert stage is not None
        if stage.parent_id is None:
            raise ProductionError(ErrorKind.INVALID_INPUT, "Final assembly cannot be removed")
        removed = {stage_id}
        while True:
            descendants = {step.id for step in production.stages if step.parent_id in removed}
            if descendants <= removed:
                break
            removed.update(descendants)
        if any(entry.stage_id in removed for entry in production.entries):
            raise ProductionError(
                ErrorKind.CONFLICT, "Move or delete recorded expenses before removing these stages"
            )
        parent = get_production_stage(production, stage.parent_id)
        assert parent is not None
        for material in parent.materials:
            if material.supplied_by == stage_id:
                material.supplied_by = None
                material.buy_instead = False
        parent.estimated_materials = None
        production.stages = [step for step in production.stages if step.id not in removed]
        return await self._productions.persist(production)

    async def set_stage_source(
        self, user_id: UUID, production_id: UUID, stage_id: UUID, source: Literal["buy", "build"]
    ) -> Production:
        production = await self._productions.get(user_id, production_id, lock=True)
        stage = get_production_stage(production, stage_id)
        assert stage is not None
        if stage.parent_id is None:
            raise ProductionError(
                ErrorKind.INVALID_INPUT, "Final assembly must remain a build stage"
            )
        parent = get_production_stage(production, stage.parent_id)
        assert parent is not None
        for material in parent.materials:
            if material.supplied_by == stage.id:
                material.buy_instead = source == "buy"
        parent.estimated_materials = None
        return await self._productions.persist(production)
