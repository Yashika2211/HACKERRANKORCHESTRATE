"""Turn report snapshots into one primary and secondary metric per ad and scope."""
from dataclasses import dataclass, field

# Exports that the data itself describes as non-controlling.
_PROVISIONAL = ("dashboard export", "dashboard placeholder", "provisional browser-session")


def pick_snapshot(rows: list[dict], latest_only: bool = False) -> dict | None:
    """Latest controlling snapshot among rows already filtered to `as_of`.

    A reconciled report outranks a later dashboard export. A newer pending
    snapshot hides older numbers: pending is not zero and not the old value.
    """
    if not rows:
        return None
    controlling = [r for r in rows if not any(
        w in (r.get("measurement_definition") or "").lower() for w in _PROVISIONAL)]
    return (rows if latest_only or not controlling else controlling)[-1]


@dataclass
class Cell:
    """Performance of one ad in one scope, pooled over its deliveries."""
    ad_id: str
    scope_id: str
    spend: float = 0.0
    outcomes: int | None = None
    numerator: int | None = None
    denominator: int | None = None
    secondary_status: str = "unavailable"
    delivery_ids: list = field(default_factory=list)
    outcome_ids: list = field(default_factory=list)
    secondary_ids: list = field(default_factory=list)
    settles_on: str | None = None

    @property
    def rate(self) -> float | None:
        if self.numerator is None or not self.denominator:
            return None
        return 100.0 * self.numerator / self.denominator

    @property
    def cost_per_outcome(self) -> float | None:
        return self.spend / self.outcomes if self.outcomes else None


def passes(rate: float | None, operator: str, limit: float) -> bool | None:
    if rate is None:
        return None
    if operator == "<=":
        return rate <= limit + 1e-9
    if operator == ">=":
        return rate >= limit - 1e-9
    raise ValueError(f"Unsupported operator {operator}")


def rate_for(tools, delivery_ids, metric: str, as_of: str, latest_only: bool = True):
    """Pooled numerator/denominator for a rate metric across deliveries."""
    numerator = denominator = 0
    ids, settles, status = [], None, "confirmed"
    for delivery_id in delivery_ids:
        row = pick_snapshot(tools.secondary_reports(delivery_id, as_of, metric), latest_only)
        if row is None:
            status = "unavailable"
            continue
        ids.append(row["report_id"])
        if row["numerator"] is None:
            status, settles = "pending", row["settles_on"]
            continue
        numerator += row["numerator"]
        denominator += row["denominator"]
    if status != "confirmed" or not denominator:
        return None, None, "unavailable" if status == "confirmed" else status, ids, settles
    return numerator, denominator, status, ids, settles


def build_cell(tools, request, scope_id: str, ad_id: str, deliveries: list[dict]) -> Cell:
    cell = Cell(ad_id=ad_id, scope_id=scope_id)
    cell.delivery_ids = [d["delivery_id"] for d in deliveries]
    cell.spend = round(sum(d["spend_usd"] for d in deliveries), 2)
    total = 0
    for delivery_id in cell.delivery_ids:
        row = pick_snapshot(tools.outcome_reports(delivery_id, request.as_of, request.success_event))
        if row is None or row["count"] is None:
            total = None
        elif total is not None:
            total += row["count"]
        if row is not None:
            cell.outcome_ids.append(row["report_id"])
    cell.outcomes = total
    (cell.numerator, cell.denominator, cell.secondary_status,
     cell.secondary_ids, cell.settles_on) = rate_for(
        tools, cell.delivery_ids, request.secondary_metric, request.as_of)
    return cell


def build_cells(tools, request) -> list[Cell]:
    """One cell for every campaign ad that ran in an eligible scope of this case."""
    ads = {a["ad_id"] for a in tools.campaign_ads(request.campaign_id)}
    cells = []
    for scope in tools.case_scopes(request.case_id):
        if not scope["eligible"]:
            continue
        by_ad: dict = {}
        for delivery in tools.scope_deliveries(scope["scope_id"], request.as_of):
            if delivery["ad_id"] in ads:
                by_ad.setdefault(delivery["ad_id"], []).append(delivery)
        for ad_id in sorted(by_ad):
            cells.append(build_cell(tools, request, scope["scope_id"], ad_id, by_ad[ad_id]))
    return cells
