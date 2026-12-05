from dataclasses import replace
from decimal import Decimal

from app.domains.local_supply.allocation import CargoCandidate, allocate_cargo
from app.domains.local_supply.enums import SupplyPriceBasis
from app.domains.local_supply.models import SupplyCargoRequest


def candidate(
    type_id: int = 1,
    volume: str = "1",
    cost: str = "10",
    net: str = "30",
    cap: int = 2,
    stock: int = 3,
) -> CargoCandidate:
    return CargoCandidate(
        type_id=type_id,
        name=f"Item {type_id}",
        system_id=1,
        system_name="One",
        station_id=3,
        station_name="Station",
        volume=Decimal(volume),
        cost=Decimal(cost),
        net_sale=Decimal(net),
        sale_price=Decimal(net),
        source_level=0,
        source_available=stock,
        destination_cap=cap,
        price_basis=SupplyPriceBasis.SCENARIO,
    )


def request(capacity: str = "100", budget: str = "100") -> SupplyCargoRequest:
    return SupplyCargoRequest(systems=["One"], capacity_m3=capacity, budget=budget)


def test_shared_source_stock_is_not_allocated_twice() -> None:
    first = candidate()
    second = replace(first, system_id=2, system_name="Two", net_sale=Decimal(20))
    plan = allocate_cargo([first, second], request(), 2)
    assert sum(line.quantity for line in plan.lines) == 3
    assert next(line for line in plan.lines if line.system_id == 1).quantity == 2
    assert plan.profit == 50
    assert plan.buy_list == "Item 1\t3"


def test_optimizer_finds_better_combination_than_profit_per_unit_greedy() -> None:
    large = candidate(1, volume="6", cost="5", net="17", cap=1, stock=1)
    small = candidate(2, volume="5", cost="5", net="14", cap=2, stock=2)
    plan = allocate_cargo([large, small], request(capacity="10"), 2)
    assert [(line.type_id, line.quantity) for line in plan.lines] == [(2, 2)]
    assert plan.profit == 18
    assert plan.used_m3 == 10


def test_exact_decimal_budget_and_capacity_never_exceeded() -> None:
    value = candidate(volume="0.1", cost="0.1", net="1", cap=100, stock=100)
    query = request(capacity="0.3", budget="0.3")
    plan = allocate_cargo([value], query, 2)
    assert plan.used_m3 <= query.capacity_m3
    assert plan.investment <= query.budget
    assert sum(line.quantity for line in plan.lines) == 3


def test_unaffordable_or_oversized_items_are_not_packed() -> None:
    plan = allocate_cargo([candidate(volume="101")], request(), 2)
    assert plan.lines == []
    assert plan.investment == 0
    assert plan.used_m3 == 0


def test_empty_candidate_set_returns_empty_plan() -> None:
    assert allocate_cargo([], request(), 2).lines == []
