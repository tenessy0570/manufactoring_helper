"""Executable material purchases for a whole-run manufacturing batch."""

from decimal import Decimal

from app.domains.manufacturing.models import Recipe
from app.domains.market.models import MarketPrice


def price_material_batch(
    recipe: Recipe, quotes: dict[int, MarketPrice], runs: int, tolerance: Decimal
) -> tuple[int, dict[int, MarketPrice]]:
    required: dict[int, int] = {}
    for material in recipe.materials:
        required[material.type_id] = required.get(material.type_id, 0) + material.quantity
    books = {}
    for type_id, quantity in required.items():
        quote = quotes[type_id]
        if quote.sell_price is None or quote.sell_levels is None:
            return 0, {}
        ceiling = quote.sell_price * (1 + tolerance / 100)
        levels = sorted(
            (level for level in quote.sell_levels if level.price <= ceiling and level.volume > 0),
            key=lambda level: level.price,
        )
        books[type_id] = levels
        runs = min(runs, sum(level.volume for level in levels) // quantity)
    if runs == 0:
        return 0, {}
    priced = {}
    for type_id, quantity in required.items():
        remaining = quantity * runs
        cost = Decimal(0)
        for level in books[type_id]:
            taken = min(remaining, level.volume)
            cost += level.price * taken
            remaining -= taken
            if remaining == 0:
                break
        priced[type_id] = quotes[type_id].model_copy(
            update={"sell_price": cost / (quantity * runs)}
        )
    return runs, priced
