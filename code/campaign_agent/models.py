"""Plain records passed between retrieval tools and the decision engine."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Request:
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: float | None
    incentive_cost_usd: float | None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float

    @classmethod
    def from_row(cls, row: dict) -> "Request":
        number = lambda v: float(v) if v not in (None, "") else None
        return cls(
            case_id=row["case_id"], campaign_id=row["campaign_id"], question=row["question"],
            as_of=row["as_of"], decision_deadline=row["decision_deadline"],
            budget_usd=float(row["budget_usd"]), objective=row["objective"],
            success_event=row["success_event"],
            outcome_value_usd=number(row["outcome_value_usd"]),
            incentive_cost_usd=number(row["incentive_cost_usd"]),
            secondary_metric=row["secondary_metric"],
            secondary_operator=row["secondary_operator"],
            secondary_limit_pct=float(row["secondary_limit_pct"]))


@dataclass
class Constraint:
    """A rate that must pass before an ad may be funded in a scope."""
    metric: str
    operator: str
    limit: float
    latest_snapshot_only: bool = True


@dataclass
class Spec:
    """Interpretation of the free-text question. Filled by the LLM; empty by default."""
    extra_constraints: list = field(default_factory=list)
    value_per_outcome: dict = field(default_factory=dict)  # ad_id -> USD
    min_outcomes: int | None = None
    shared_caps: list = field(default_factory=list)        # [{"ad_ids": [...], "max_usd": x}]
    full_blocks: bool = False                              # pick at most one whole block
    excluded_ads: dict = field(default_factory=dict)       # (scope_id, ad_id) -> reason
    ignored_limits: set = field(default_factory=set)       # limit_ids not approved for this booking
