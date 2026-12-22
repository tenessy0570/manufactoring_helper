from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID, uuid4

from app.core.application_errors import ErrorKind
from app.core.config import DEFAULT_REFRESH, RefreshPolicy
from app.core.freshness import get_refresh_deadline
from app.core.repository import UnitOfWork
from app.domains.accounts.preferences import ProductionDefaultsService
from app.domains.catalog.models import ItemTypeClause
from app.domains.catalog.repository import ItemTypeRepository
from app.domains.catalog.technology import ComponentTechnologyService
from app.domains.invention.models import ShoppingOption, ShoppingPlan
from app.domains.invention.shopping import ShoppingService, round_up_quantity
from app.domains.manufacturing.models import Material
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.market.enums import OrderSide
from app.domains.production.errors import ProductionError
from app.domains.production.models import (
    BatchInput,
    DecryptorEstimate,
    Entry,
    EntryInput,
    Estimate,
    EstimateInput,
    Production,
    ProductionCreate,
    ProductionDetails,
    ProductionPurchaseList,
    ProductionStage,
    PurchaseListInput,
    PurchaseMaterial,
    StageSettings,
)
from app.domains.production.repository import ProductionRepository


class ProductionService:
    def __init__(
        self,
        repository: ProductionRepository,
        catalog: ItemTypeRepository,
        unit_of_work: UnitOfWork,
        technology: ComponentTechnologyService | None = None,
        production_defaults: ProductionDefaultsService | None = None,
    ) -> None:
        self.repository, self.catalog, self.unit_of_work = repository, catalog, unit_of_work
        self._technology = technology
        self._production_defaults = production_defaults

    async def find(self, user_id: UUID, offset: int = 0, limit: int = 50) -> list[Production]:
        return await self.repository.find(user_id, offset, limit)

    async def get(self, user_id: UUID, production_id: UUID, lock: bool = False) -> Production:
        production = await self.repository.get(user_id, production_id, lock)
        if production is None:
            raise ProductionError(ErrorKind.NOT_FOUND, "Production not found")
        if self._technology is not None:
            for stage in production.stages:
                if stage.requires_invention is None:
                    try:
                        group = await self._technology.get_meta_group_id(stage.type_id)
                        stage.requires_invention = None if group is None else group == 2
                    except Exception:
                        pass
        return production

    async def persist(self, production: Production) -> Production:
        production.updated_at = datetime.now(UTC)
        try:
            await self.repository.save(production)
            await self.unit_of_work.commit()
        except BaseException:
            await self.unit_of_work.rollback()
            raise
        return production

    async def create(self, user_id: UUID, data: ProductionCreate) -> Production:
        items = await self.catalog.find(ItemTypeClause(type_ids=[data.type_id], is_active=None))
        if not items:
            raise ProductionError(ErrorKind.INVALID_INPUT, "Select a product from the catalog")
        now = datetime.now(UTC)
        defaults = (
            (await self._production_defaults.get_defaults(user_id)).model_dump()
            if self._production_defaults is not None
            else {}
        )
        return await self.persist(
            Production(
                **data.model_dump(),
                id=uuid4(),
                user_id=user_id,
                name=items[0].name,
                created_at=now,
                updated_at=now,
                estimate_settings=StageSettings(**defaults),
            )
        )

    async def update(
        self, user_id: UUID, production_id: UUID, data: ProductionDetails
    ) -> Production:
        production = await self.get(user_id, production_id, lock=True)
        production.units, production.comment, production.status = (
            data.units,
            data.comment,
            data.status,
        )
        production.actual_units = data.actual_units
        root = next((stage for stage in production.stages if stage.parent_id is None), None)
        if root is not None:
            root.actual_units = data.actual_units
            if data.units is not None:
                root.required_units = data.units
        return await self.persist(production)

    async def save_entry(
        self, user_id: UUID, production_id: UUID, data: EntryInput, entry_id: UUID | None = None
    ) -> Production:
        production = await self.get(user_id, production_id, lock=True)
        if data.stage_id is not None:
            get_production_stage(production, data.stage_id)
            if data.kind == "income":
                raise ProductionError(
                    ErrorKind.INVALID_INPUT, "Record sales against the whole batch"
                )
        if entry_id is None:
            production.entries.append(
                Entry(**data.model_dump(), id=uuid4(), created_at=datetime.now(UTC))
            )
        else:
            existing = next((entry for entry in production.entries if entry.id == entry_id), None)
            if existing is None:
                raise ProductionError(ErrorKind.NOT_FOUND, "Entry not found")
            existing.kind, existing.amount, existing.comment = data.kind, data.amount, data.comment
            existing.stage_id = data.stage_id
        return await self.persist(production)

    async def delete_entry(self, user_id: UUID, production_id: UUID, entry_id: UUID) -> Production:
        production = await self.get(user_id, production_id, lock=True)
        remaining = [entry for entry in production.entries if entry.id != entry_id]
        if len(remaining) == len(production.entries):
            raise ProductionError(ErrorKind.NOT_FOUND, "Entry not found")
        production.entries = remaining
        return await self.persist(production)

    async def delete(self, user_id: UUID, production_id: UUID) -> None:
        await self.get(user_id, production_id, lock=True)
        try:
            await self.repository.delete(user_id, production_id)
            await self.unit_of_work.commit()
        except BaseException:
            await self.unit_of_work.rollback()
            raise


class ProductionEstimateService:
    def __init__(
        self,
        productions: ProductionService,
        market: ManufacturingRepository,
        shopping: ShoppingService,
        refresh_policy: RefreshPolicy = DEFAULT_REFRESH,
    ) -> None:
        self.productions, self.market, self.shopping = productions, market, shopping
        self._refresh_policy = refresh_policy

    async def estimate_cost(
        self, user_id: UUID, production_id: UUID, data: EstimateInput
    ) -> Estimate:
        production = await self.productions.get(user_id, production_id)
        stage = get_production_stage(production, data.stage_id)
        data = apply_estimate_defaults(production, stage, data)
        type_id = stage.type_id if stage else production.type_id
        if data.kind == "invention":
            assert data.units is not None
            plan, selected = await self.get_invention_option(type_id, data, user_id=user_id)
            if selected.estimated_cost is None:
                raise ProductionError(
                    ErrorKind.CONFLICT,
                    "Prices for this decryptor option are missing. Try another option.",
                )
            amount = selected.estimated_cost
            description = (
                f"{data.units:,} units; {selected.decryptor_name or 'No decryptor'}; "
                f"{selected.attempts} expected attempts; "
                f"{selected.probability * 100:.1f}% chance; "
                f"{selected.runs_per_copy} runs / T2 BPC. "
                "Uses account invention skills; excludes T1 BPC costs."
            )
            return Estimate(
                amount=amount.quantize(Decimal(".01"), rounding=ROUND_HALF_UP),
                description=description,
                stale=plan.stale,
                complete_comparison=plan.complete_pricing,
                selected_decryptor_id=selected.decryptor_id,
                decryptor_options=[
                    DecryptorEstimate(
                        decryptor_id=option.decryptor_id,
                        name=option.decryptor_name
                        if option.decryptor_id is not None
                        else "No decryptor",
                        probability=option.probability,
                        runs_per_copy=option.runs_per_copy,
                        estimated_cost=option.estimated_cost,
                        is_best=plan.best is not None
                        and option.decryptor_id == plan.best.decryptor_id,
                    )
                    for option in plan.options
                ],
            )
        state = (await self.market.get_recipes([type_id])).get(type_id)
        if state is None or state.recipe is None:
            raise ProductionError(
                ErrorKind.CONFLICT,
                "No saved manufacturing recipe. Wait for the background recipe sync.",
            )
        recipe = state.recipe
        runs = get_manufacturing_run_count(data, recipe.units)
        stale = state.expires_at <= datetime.now(UTC)
        if data.kind == "manufacturing":
            if recipe.estimated_item_value is None and (
                data.facility_tax or data.system_cost_index
            ):
                raise ProductionError(
                    ErrorKind.CONFLICT,
                    "Recipe needs an estimated item value. Wait for its refresh.",
                )
            amount = runs * (
                recipe.job_cost
                + (recipe.estimated_item_value or Decimal(0))
                * (data.facility_tax + data.system_cost_index)
                / 100
            )
            description = f"{runs:,} runs; base/SCC charge plus facility tax and system cost index."
        else:
            supplied_ids = get_supplied_material_ids(production, stage)
            materials = get_purchased_materials(production, stage, recipe.materials, runs)
            quotes = await self.market.get_quotes(
                data.hub_id, [material.type_id for material in materials]
            )
            amount = Decimal(0)
            for material in materials:
                quote = quotes.get(material.type_id)
                price = (
                    None
                    if quote is None
                    else quote.buy_price
                    if data.material_order_type == OrderSide.BUY.value
                    else quote.sell_price
                )
                if price is None or price <= 0:
                    raise ProductionError(
                        ErrorKind.CONFLICT,
                        "Material prices are missing. Try another hub or wait for the market sync.",
                    )
                amount += material.quantity * price
                assert quote is not None
                stale = stale or get_refresh_deadline(
                    quote.synced_at, self._refresh_policy.market
                ) <= datetime.now(UTC)
            if data.material_order_type == OrderSide.BUY.value:
                amount *= 1 + data.buy_broker_fee / 100
            description = (
                f"{runs:,} runs / {runs * recipe.units:,} units; "
                f"{data.hub_id.title()} {data.material_order_type} prices; ME 0."
            )
            if supplied_ids:
                description += (
                    " Internally supplied quantities excluded; costs belong to their stages."
                )
        return Estimate(
            amount=amount.quantize(Decimal(".01"), rounding=ROUND_HALF_UP),
            description=description,
            stale=stale,
        )

    async def get_invention_option(
        self, type_id: int, data: EstimateInput | PurchaseListInput, *, user_id: UUID | None = None
    ) -> tuple[ShoppingPlan, ShoppingOption]:
        assert data.units is not None
        plan = await self.shopping.get_shopping_plan(
            type_id, data.units, data.hub_id, user_id=user_id
        )
        selected = (
            plan.best
            if data.decryptor_id == "best"
            else next(
                (option for option in plan.options if option.decryptor_id == data.decryptor_id),
                None,
            )
        )
        if selected is None:
            raise ProductionError(
                ErrorKind.CONFLICT if data.decryptor_id == "best" else ErrorKind.INVALID_INPUT,
                "No priced invention plan. Prepare it in Invention shopping, then retry."
                if data.decryptor_id == "best"
                else "This decryptor is not available for this blueprint.",
            )
        return plan, selected

    async def get_purchase_list(
        self, user_id: UUID, production_id: UUID, data: PurchaseListInput
    ) -> ProductionPurchaseList:
        production = await self.productions.get(user_id, production_id)
        stage = get_production_stage(production, data.stage_id)
        data = apply_estimate_defaults(production, stage, data)
        type_id = stage.type_id if stage else production.type_id
        if data.kind == "invention":
            assert data.units is not None
            plan, selected = await self.get_invention_option(type_id, data, user_id=user_id)
            return ProductionPurchaseList(
                materials=[
                    PurchaseMaterial(type_id=material.type_id, quantity=material.quantity)
                    for material in selected.materials
                ],
                description=(
                    f"{selected.attempts:,} expected attempts; "
                    f"{selected.decryptor_name or 'No decryptor'}. "
                    "Uses account invention skills. T1 BPCs excluded; success is not guaranteed."
                ),
                stale=plan.stale,
            )
        state = (await self.market.get_recipes([type_id])).get(type_id)
        if state is None or state.recipe is None:
            raise ProductionError(
                ErrorKind.CONFLICT,
                "No saved manufacturing recipe. Wait for the background recipe sync.",
            )
        runs = get_manufacturing_run_count(data, state.recipe.units)
        supplied_ids = get_supplied_material_ids(production, stage)
        return ProductionPurchaseList(
            materials=get_purchased_materials(production, stage, state.recipe.materials, runs),
            description=(
                f"{runs:,} runs / {runs * state.recipe.units:,} units; ME 0. "
                "Internally supplied quantities are excluded."
                if supplied_ids
                else f"{runs:,} runs / {runs * state.recipe.units:,} units; ME 0."
            ),
            stale=state.expires_at <= datetime.now(UTC),
        )


def get_manufacturing_run_count(data: BatchInput, units_per_run: int) -> int:
    if data.manufacturing_runs is not None:
        return data.manufacturing_runs
    assert data.units is not None
    return round_up_quantity(Decimal(data.units) / units_per_run)


def get_production_stage(production: Production, stage_id: UUID | None) -> ProductionStage | None:
    if stage_id is None:
        return None
    stage = next((stage for stage in production.stages if stage.id == stage_id), None)
    if stage is None:
        raise ProductionError(ErrorKind.NOT_FOUND, "Production stage not found")
    return stage


def get_supplied_material_ids(production: Production, stage: ProductionStage | None) -> set[int]:
    # Legacy callers still target final assembly; never charge linked components again.
    if stage is None:
        stage = next((step for step in production.stages if step.parent_id is None), None)
    return (
        {
            material.type_id
            for material in stage.materials
            if material.supplied_by and not material.buy_instead
        }
        if stage
        else set()
    )


def get_purchased_materials(
    production: Production, stage: ProductionStage | None, materials: Sequence[Material], runs: int
) -> list[PurchaseMaterial]:
    if stage is None:
        stage = next((step for step in production.stages if step.parent_id is None), None)
    sources = (
        {m.type_id: m.supplied_by for m in stage.materials if not m.buy_instead} if stage else {}
    )
    result = []
    for material in materials:
        quantity = material.quantity * runs
        supplier_id = sources.get(material.type_id)
        if supplier_id is not None:
            supplier = get_production_stage(production, supplier_id)
            assert supplier is not None
            available = (
                supplier.actual_units
                if supplier.actual_units is not None
                else supplier.manufacturing_runs * supplier.units_per_run
            )
            quantity = max(0, quantity - available)
        if quantity:
            result.append(PurchaseMaterial(type_id=material.type_id, quantity=quantity))
    return result


def apply_estimate_defaults[BatchInputT: BatchInput](
    production: Production, stage: ProductionStage | None, data: BatchInputT
) -> BatchInputT:
    settings = stage.settings if stage is not None else production.estimate_settings
    if settings is None:
        return data
    return data.model_copy(
        update={
            field: value
            for field, value in settings.model_dump().items()
            if field in type(data).model_fields and field not in data.model_fields_set
        }
    )
