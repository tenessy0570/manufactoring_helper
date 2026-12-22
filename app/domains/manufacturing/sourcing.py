from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from app.domains.catalog.repository import ItemTypeRepository
from app.domains.invention.models import InventionSettings
from app.domains.invention.personalization import InventionPersonalizer
from app.domains.invention.repository import InventionRepository
from app.domains.manufacturing.models import (
    CalculatorQuery,
    MaterialSource,
    RecipeState,
    SourcingDecision,
    SourcingPlan,
)
from app.domains.manufacturing.repository import ManufacturingRepository
from app.domains.market.enums import OrderSide
from app.domains.market.models import MarketPrice


class MaterialSourcingService:
    """Compare full-batch purchase and recursive manufacturing costs, without free leftovers."""

    def __init__(
        self,
        repository: ManufacturingRepository,
        catalog: ItemTypeRepository,
        invention: InventionRepository,
        sync_recipe: Callable[[int], Awaitable[bool]],
        max_depth: int = 8,
        max_types: int = 100,
        resolve_meta_group: Callable[[int], Awaitable[int | None]] | None = None,
        personalizer: InventionPersonalizer | None = None,
    ) -> None:
        self._repository, self._catalog, self._invention = repository, catalog, invention
        self._personalizer = personalizer
        self._resolve_meta_group = resolve_meta_group
        self._sync_recipe = sync_recipe
        self._max_depth, self._max_types = max_depth, max_types

    async def plan(
        self, type_id: int, query: CalculatorQuery, *, user_id: UUID | None = None
    ) -> SourcingPlan | None:
        root = (await self._repository.get_recipes([type_id])).get(type_id)
        if root is None or root.recipe is None:
            return None
        states: dict[int, RecipeState | None] = {type_id: root}
        quotes: dict[int, MarketPrice | None] = {}
        meta_groups: dict[int, int | None] = {}
        warnings: set[str] = set()
        complete = True
        hub = query.material_hub_id or query.hub_id
        broker_rate = (
            query.buy_broker_fee / 100
            if query.material_order_type == OrderSide.BUY.value
            else Decimal(0)
        )

        async def choose(
            material_id: int, quantity: int, path: tuple[int, ...]
        ) -> SourcingDecision | None:
            nonlocal complete
            if material_id not in quotes:
                quotes[material_id] = (await self._repository.get_quotes(hub, [material_id])).get(
                    material_id
                )
            quote = quotes[material_id]
            price = (
                (
                    quote.buy_price
                    if query.material_order_type == OrderSide.BUY.value
                    else quote.sell_price
                )
                if quote
                else None
            )
            purchase = None if price is None else price * quantity
            bought = (
                SourcingDecision(
                    type_id=material_id,
                    quantity=quantity,
                    source=MaterialSource.BUY,
                    cost=purchase,
                    broker_fee=purchase * broker_rate,
                    purchase_cost=purchase,
                )
                if purchase is not None
                else None
            )
            if quote is not None and quote.expires_at <= datetime.now(UTC):
                warnings.add("Some material quotes are due for refresh.")
            if material_id in path or len(path) > self._max_depth:
                complete = False
                warnings.add("A cyclic or too-deep branch was limited to market purchase.")
                return bought
            if material_id not in states:
                if len(states) >= self._max_types:
                    complete = False
                    warnings.add(
                        "Recipe exploration limit reached; remaining branches use market purchase."
                    )
                    return bought
                state = (await self._repository.get_recipes([material_id])).get(material_id)
                if state is None or state.expires_at <= datetime.now(UTC):
                    try:
                        await self._sync_recipe(material_id)
                        state = (await self._repository.get_recipes([material_id])).get(material_id)
                    except Exception:
                        complete = False
                        warnings.add(
                            "Some recipes could not be refreshed; comparison is incomplete."
                        )
                states[material_id] = state
            state = states[material_id]
            if state is None or state.recipe is None:
                return bought
            recipe = state.recipe
            if state.expires_at <= datetime.now(UTC):
                warnings.add("Some component recipes are due for refresh.")
            if recipe.estimated_item_value is None and (
                query.facility_tax or query.system_cost_index
            ):
                complete = False
                warnings.add("Missing component installation values; using market purchase.")
                return bought
            runs = (quantity + recipe.units - 1) // recipe.units
            invention_cost = Decimal(0)
            preparation_seconds = Decimal(0)
            if (
                query.include_invention_cost
                or query.include_invention_time
                or query.include_copying_time
            ):
                metadata = await self._catalog.get(material_id)
                meta_group = metadata.meta_group_id if metadata is not None else None
                if meta_group is None and self._resolve_meta_group is not None:
                    if material_id not in meta_groups:
                        try:
                            meta_groups[material_id] = await self._resolve_meta_group(material_id)
                        except Exception:
                            meta_groups[material_id] = None
                    meta_group = meta_groups[material_id]
                if meta_group is None:
                    complete = False
                    warnings.add("Unknown component technology groups; using market purchase.")
                    return bought
                if meta_group == 2:
                    settings = InventionSettings(
                        type_id=material_id, hub_id=hub, order_type=query.material_order_type
                    )
                    request = (await self._invention.get_requests([settings.key])).get(settings.key)
                    if (
                        request is not None
                        and self._personalizer is not None
                        and user_id is not None
                    ):
                        request = (
                            await self._personalizer.personalize_requests(
                                {settings.key: request}, user_id
                            )
                        )[settings.key]
                    if (
                        request is None
                        or request.status != "ready"
                        or request.result is None
                        or request.result.best is None
                        or request.result.best.expected_cost_per_unit is None
                    ):
                        complete = False
                        warnings.add(
                            "Component invention costs not prepared; using market purchase."
                        )
                        return bought
                    if request.expires_at <= datetime.now(UTC):
                        warnings.add("Some cached component invention costs are due for refresh.")
                    invention_cost = (
                        request.result.best.expected_cost_per_unit * runs * recipe.units
                        if query.include_invention_cost
                        else Decimal(0)
                    )
                    plan = request.result.best.plan
                    if (query.include_invention_time and plan.seconds_per_attempt is None) or (
                        query.include_copying_time and plan.copying_seconds_per_run is None
                    ):
                        complete = False
                        warnings.add(
                            "Component preparation time unavailable; using market purchase."
                        )
                        return bought
                    per_attempt = (
                        (plan.seconds_per_attempt or Decimal(0))
                        if query.include_invention_time
                        else Decimal(0)
                    )
                    if query.include_copying_time:
                        per_attempt += plan.copying_seconds_per_run or Decimal(0)
                    preparation_seconds = (
                        Decimal(runs) / plan.runs_per_copy / plan.probability * per_attempt
                    )
            children = []
            for ingredient in recipe.materials:
                child = await choose(
                    ingredient.type_id, ingredient.quantity * runs, (*path, material_id)
                )
                if child is None:
                    complete = False
                    warnings.add("A manufacturing branch lacks input prices and was not selected.")
                    return bought
                children.append(child)
            job_cost = runs * (
                recipe.job_cost
                + (recipe.estimated_item_value or Decimal(0))
                * (query.facility_tax + query.system_cost_index)
                / 100
            )
            cost = sum((child.cost for child in children), Decimal(0)) + job_cost + invention_cost
            broker = sum((child.broker_fee for child in children), Decimal(0))
            if bought is not None and cost + broker >= bought.cost + bought.broker_fee:
                return bought
            return SourcingDecision(
                type_id=material_id,
                quantity=quantity,
                source=MaterialSource.BUILD,
                cost=cost,
                broker_fee=broker,
                purchase_cost=purchase,
                manufacturing_runs=runs,
                produced_units=runs * recipe.units,
                job_cost=job_cost,
                invention_cost=invention_cost,
                manufacturing_seconds=runs * recipe.seconds
                + sum((child.manufacturing_seconds for child in children), Decimal(0)),
                preparation_seconds=preparation_seconds
                + sum((child.preparation_seconds for child in children), Decimal(0)),
                children=children,
            )

        materials = []
        for ingredient in root.recipe.materials:
            node = await choose(
                ingredient.type_id, ingredient.quantity * query.manufacturing_runs, (type_id,)
            )
            if node is None:
                return None
            materials.append(node)
        material_cost = sum((node.cost for node in materials), Decimal(0))
        broker_fee = sum((node.broker_fee for node in materials), Decimal(0))
        market_cost = sum(
            ((node.purchase_cost or Decimal(0)) * (1 + broker_rate) for node in materials),
            Decimal(0),
        )
        if not query.include_invention_cost:
            warnings.add(
                "Invention costs are excluded for the finished product and manufactured components."
            )
        return SourcingPlan(
            materials=materials,
            warnings=sorted(warnings),
            complete=complete,
            material_cost=material_cost,
            broker_fee=broker_fee,
            market_cost=market_cost,
            savings=market_cost - material_cost - broker_fee,
        )
