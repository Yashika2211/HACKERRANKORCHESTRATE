"""Read-only retrieval tools over the kickoff data.

Every tool that returns performance or limit records takes `as_of` and never
returns a record published after it.
"""
import csv
import sqlite3
from collections import defaultdict
from pathlib import Path

from .config import dataset_dir
from .models import Request


def _rows(db: Path, table: str) -> list[dict]:
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in connection.execute(f"SELECT * FROM {table}")]
    finally:
        connection.close()


def _index(rows: list[dict], *keys: str) -> dict:
    out = defaultdict(list)
    for row in rows:
        out[tuple(row[k] for k in keys)].append(row)
    return out


class Tools:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else dataset_dir()
        load = lambda name: _rows(self.root / f"{name}.sqlite", name)
        self.ads = {r["ad_id"]: r for r in load("ads")}
        self.scopes = {r["scope_id"]: r for r in load("case_scopes")}
        deliveries = load("delivery_report")
        self.deliveries = {r["delivery_id"]: r for r in deliveries}
        self._scopes_by_case = _index(list(self.scopes.values()), "case_id")
        self._deliveries_by_scope = _index(deliveries, "scope_id")
        self._outcomes = _index(load("outcome_reports"), "delivery_id")
        self._secondary = _index(load("secondary_reports"), "delivery_id")
        self._limits = _index(load("ad_limits"), "scope_id")
        tests = load("ab_tests")
        self._tests = _index(tests, "comparison_id")
        self._tests_by_delivery = _index(tests, "delivery_id")
        self._segments = _index(load("video_segment_metrics"), "delivery_id")

    # --- requests and briefs
    def requests(self, name: str = "marketing_requests.csv") -> list[Request]:
        with open(self.root / name, newline="", encoding="utf-8") as handle:
            return [Request.from_row(r) for r in csv.DictReader(handle)]

    def brief(self, campaign_id: str) -> str:
        brand = next(a["brand"] for a in self.ads.values()
                     if a["campaign_id"] == campaign_id and a["ad_source"] == "campaign")
        for path in (self.root / "campaign_briefs").glob("*.md"):
            text = path.read_text(encoding="utf-8")
            if f"`{campaign_id}`" in text:
                return text
        raise FileNotFoundError(f"No brief for {campaign_id} ({brand})")

    # --- scopes, ads, deliveries
    def case_scopes(self, case_id: str) -> list[dict]:
        return self._scopes_by_case.get((case_id,), [])

    def campaign_ads(self, campaign_id: str, source: str = "campaign") -> list[dict]:
        return [a for a in self.ads.values()
                if a["campaign_id"] == campaign_id and a["ad_source"] == source]

    def scope_deliveries(self, scope_id: str, as_of: str) -> list[dict]:
        return [d for d in self._deliveries_by_scope.get((scope_id,), [])
                if d["delivery_date"] <= as_of]

    # --- reports
    def outcome_reports(self, delivery_id: str, as_of: str, event: str | None = None) -> list[dict]:
        rows = [r for r in self._outcomes.get((delivery_id,), [])
                if r["reported_on"] <= as_of and (event is None or r["event"] == event)]
        return sorted(rows, key=lambda r: (r["reported_on"], r["report_id"]))

    def secondary_reports(self, delivery_id: str, as_of: str, metric: str) -> list[dict]:
        rows = [r for r in self._secondary.get((delivery_id,), [])
                if r["reported_on"] <= as_of and r["metric"] == metric]
        return sorted(rows, key=lambda r: (r["reported_on"], r["report_id"]))

    # --- limits, tests, video
    def limit_history(self, scope_id: str, ad_id: str, as_of: str) -> list[dict]:
        """Every limit version published by `as_of`, including future-effective ones."""
        rows = [r for r in self._limits.get((scope_id,), [])
                if r["ad_id"] == ad_id and r["reported_on"] <= as_of]
        return sorted(rows, key=lambda r: (r["effective_on"], r["reported_on"], r["limit_id"]))

    def active_limit(self, scope_id: str, ad_id: str, as_of: str,
                     ignored: set | frozenset = frozenset()) -> dict | None:
        """The latest version already in effect; it supersedes earlier ones."""
        live = [r for r in self.limit_history(scope_id, ad_id, as_of) if r["effective_on"] <= as_of and r["limit_id"] not in ignored]
        return live[-1] if live else None

    def comparisons(self, delivery_ids: set[str], as_of: str) -> dict[str, list[dict]]:
        """Completed comparisons that used any of these deliveries, with all their arms."""
        ids = {r["comparison_id"] for d in delivery_ids
               for r in self._tests_by_delivery.get((d,), []) if r["reported_on"] <= as_of}
        return {i: self._tests[(i,)] for i in sorted(ids)}

    def video_segments(self, delivery_id: str, as_of: str) -> list[dict]:
        rows = [r for r in self._segments.get((delivery_id,), []) if r["reported_on"] <= as_of]
        return sorted(rows, key=lambda r: r["segment_start_ms"])
