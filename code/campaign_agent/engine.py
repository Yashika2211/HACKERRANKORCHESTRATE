"""Deterministic eligibility, ranking and allocation."""
from dataclasses import dataclass, field

from .metrics import Cell, build_cells, passes, rate_for
from .models import Request, Spec


@dataclass
class Plan:
    allocations: list = field(default_factory=list)  # (ad_id, scope_id, usd)
    unallocated: float = 0.0
    cells: list = field(default_factory=list)
    blocked: dict = field(default_factory=dict)      # (scope_id, ad_id) -> reason
    limits: dict = field(default_factory=dict)       # (scope_id, ad_id) -> active limit row
    checks: dict = field(default_factory=dict)       # (scope_id, ad_id) -> extra constraint results


def value_per_outcome(request: Request, spec: Spec, ad_id: str) -> float | None:
    value = spec.value_per_outcome.get(ad_id, request.outcome_value_usd)
    if value is None:
        return None
    return value - (request.incentive_cost_usd or 0.0)


def score(request: Request, spec: Spec, cell: Cell) -> float | None:
    """Higher is better. None means the cell has no usable primary result."""
    if not cell.outcomes or not cell.spend:
        return None
    if request.objective == "net_value":
        value = value_per_outcome(request, spec, cell.ad_id)
        if value is None:
            return None
        net = cell.outcomes * value - cell.spend
        return net / cell.spend if net > 0 else None
    return cell.outcomes / cell.spend  # cost_per_outcome and max_confirmed_outcomes


def block_reason(tools, request: Request, spec: Spec, plan: Plan, cell: Cell) -> str | None:
    key = (cell.scope_id, cell.ad_id)
    if key in spec.excluded_ads:
        return spec.excluded_ads[key]
    if cell.outcomes is None:
        return "primary outcome is pending or missing"
    verdict = passes(cell.rate, request.secondary_operator, request.secondary_limit_pct)
    if verdict is None:
        return f"{request.secondary_metric} is {cell.secondary_status}"
    if not verdict:
        return f"{request.secondary_metric} fails the limit"
    if spec.min_outcomes and cell.outcomes < spec.min_outcomes:
        return f"fewer than {spec.min_outcomes} confirmed outcomes"
    for rule in spec.extra_constraints:
        num, den, status, ids, _ = rate_for(
            tools, cell.delivery_ids, rule.metric, request.as_of, rule.latest_snapshot_only)
        rate = 100.0 * num / den if den else None
        ok = passes(rate, rule.operator, rule.limit)
        plan.checks.setdefault(key, []).append(
            {"metric": rule.metric, "value": rate, "status": status, "passes": ok,
             "report_ids": ids})
        if not ok:
            return f"{rule.metric} is {status}" if ok is None else f"{rule.metric} fails the limit"
    limit = plan.limits.get(key)
    if limit is not None:
        if limit["max_spend_usd"] == 0 or limit["remaining_capacity"] == 0:
            return f"{limit['limit_id']} sets no room for this ad"
    if score(request, spec, cell) is None:
        return "no positive result for the objective"
    return None


def ad_room(plan: Plan, cell: Cell) -> float:
    """Spend the ad-specific limit allows in this scope."""
    limit = plan.limits.get((cell.scope_id, cell.ad_id))
    if limit is None:
        return float("inf")
    room = float("inf") if limit["max_spend_usd"] is None else limit["max_spend_usd"]
    if limit["remaining_capacity"] is not None and cell.cost_per_outcome:
        room = min(room, limit["remaining_capacity"] * cell.cost_per_outcome)
    return room


def allocate(tools, request: Request, spec: Spec | None = None) -> Plan:
    spec = spec or Spec()
    plan = Plan(cells=build_cells(tools, request))
    scope_room = {s["scope_id"]: (s["max_spend_usd"] if s["max_spend_usd"] is not None
                                  else request.budget_usd)
                  for s in tools.case_scopes(request.case_id) if s["eligible"]}
    candidates = []
    for cell in plan.cells:
        key = (cell.scope_id, cell.ad_id)
        limit = tools.active_limit(cell.scope_id, cell.ad_id, request.as_of)
        if limit:
            plan.limits[key] = limit
        reason = block_reason(tools, request, spec, plan, cell)
        if reason:
            plan.blocked[key] = reason
        else:
            candidates.append(cell)
    candidates.sort(key=lambda c: (-score(request, spec, c), -c.outcomes, c.rate or 0,
                                   c.scope_id, c.ad_id))
    remaining = request.budget_usd
    shared = [dict(c, room=c["max_usd"]) for c in spec.shared_caps]
    for cell in candidates:
        room = min(remaining, scope_room[cell.scope_id], ad_room(plan, cell))
        for cap in shared:
            if cell.ad_id in cap["ad_ids"]:
                room = min(room, cap["room"])
        room = int(room * 100 + 1e-6) / 100
        if room <= 0:
            continue
        plan.allocations.append((cell.ad_id, cell.scope_id, room))
        remaining = round(remaining - room, 2)
        scope_room[cell.scope_id] = round(scope_room[cell.scope_id] - room, 2)
        for cap in shared:
            if cell.ad_id in cap["ad_ids"]:
                cap["room"] = round(cap["room"] - room, 2)
    plan.unallocated = remaining
    return plan
