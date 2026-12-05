from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from app.domains.local_supply.enums import SupplyPriceBasis
from app.domains.local_supply.models import SupplyCargoLine, SupplyCargoPlan, SupplyCargoRequest


@dataclass(frozen=True)
class CargoCandidate:
    type_id: int
    name: str
    system_id: int
    system_name: str
    station_id: int
    station_name: str
    volume: Decimal
    cost: Decimal
    net_sale: Decimal
    sale_price: Decimal
    source_level: int
    source_available: int
    destination_cap: int
    price_basis: SupplyPriceBasis
    station_estimated: bool = False

    @property
    def profit(self) -> Decimal:
        return self.net_sale - self.cost


def allocate_cargo(
    candidates: list[CargoCandidate], query: SupplyCargoRequest, seconds: float
) -> SupplyCargoPlan:
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp  # type: ignore[import-untyped]

    plan = SupplyCargoPlan(
        source_hub=query.source_hub, capacity_m3=query.capacity_m3, budget=query.budget
    )
    if not candidates:
        return plan
    source_keys = sorted({(row.type_id, row.source_level) for row in candidates})
    destination_keys = sorted({(row.system_id, row.type_id) for row in candidates})
    rows = [
        np.array([float(row.volume / query.capacity_m3) for row in candidates]),
        np.array([float(row.cost / query.budget) for row in candidates]),
    ]
    for key in source_keys:
        cap = next(
            row.source_available for row in candidates if (row.type_id, row.source_level) == key
        )
        rows.append(
            np.array(
                [1 / cap if (row.type_id, row.source_level) == key else 0 for row in candidates]
            )
        )
    for key in destination_keys:
        cap = next(row.destination_cap for row in candidates if (row.system_id, row.type_id) == key)
        rows.append(
            np.array([1 / cap if (row.system_id, row.type_id) == key else 0 for row in candidates])
        )
    result = milp(
        c=np.array([-float(row.profit) for row in candidates]),
        integrality=np.ones(len(candidates)),
        bounds=Bounds(
            0, np.array([min(row.source_available, row.destination_cap) for row in candidates])
        ),
        constraints=LinearConstraint(np.vstack(rows), 0, 1),
        options={"time_limit": seconds, "mip_rel_gap": 0.0},
    )
    if result.x is None:
        plan.warnings.append("No feasible allocation found within the solver limit.")
        return plan
    # Rebuild with Decimal and hard bounds: solver float tolerances cannot overspend or overfill.
    source_used: dict[tuple[int, int], int] = defaultdict(int)
    destination_used: dict[tuple[int, int], int] = defaultdict(int)
    grouped: dict[tuple[int, int], SupplyCargoLine] = {}
    repaired = False
    for index in sorted(range(len(candidates)), key=lambda i: candidates[i].profit, reverse=True):
        candidate = candidates[index]
        requested = max(0, round(float(result.x[index])))
        source_key = (candidate.type_id, candidate.source_level)
        destination_key = (candidate.system_id, candidate.type_id)
        amount = min(
            requested,
            candidate.source_available - source_used[source_key],
            candidate.destination_cap - destination_used[destination_key],
            int((query.capacity_m3 - plan.used_m3) // candidate.volume),
            int((query.budget - plan.investment) // candidate.cost),
        )
        repaired |= amount != requested
        if amount <= 0:
            continue
        source_used[source_key] += amount
        destination_used[destination_key] += amount
        if destination_key not in grouped:
            grouped[destination_key] = SupplyCargoLine(
                type_id=candidate.type_id,
                name=candidate.name,
                system_id=candidate.system_id,
                system_name=candidate.system_name,
                station_id=candidate.station_id,
                station_name=candidate.station_name,
                station_estimated=candidate.station_estimated,
                quantity=0,
                volume_m3=Decimal(0),
                investment=Decimal(0),
                net_sales=Decimal(0),
                profit=Decimal(0),
                price_basis=candidate.price_basis,
                sale_price=candidate.sale_price,
            )
        line = grouped[destination_key]
        line.quantity += amount
        line.volume_m3 += candidate.volume * amount
        line.investment += candidate.cost * amount
        line.net_sales += candidate.net_sale * amount
        line.profit += candidate.profit * amount
        plan.used_m3 += candidate.volume * amount
        plan.investment += candidate.cost * amount
        plan.net_sales += candidate.net_sale * amount
        plan.profit += candidate.profit * amount
    plan.lines = sorted(
        grouped.values(), key=lambda row: (row.system_name, -row.profit, row.type_id)
    )
    plan.optimal = result.status == 0 and not repaired
    totals: dict[int, tuple[str, int]] = {}
    for line in plan.lines:
        totals[line.type_id] = (
            line.name,
            totals.get(line.type_id, (line.name, 0))[1] + line.quantity,
        )
    plan.buy_list = "\n".join(f"{name}\t{quantity}" for name, quantity in sorted(totals.values()))
    if not plan.optimal:
        plan.warnings.append("Best feasible allocation found; optimality was not established.")
    return plan
