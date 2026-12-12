#!/usr/bin/env python3
"""Score the deterministic engine against the 37 worked sample plans (no LLM calls)."""
import csv
import json
import sys

from campaign_agent.engine import allocate, value_per_outcome
from campaign_agent.models import Spec
from campaign_agent.tools import Tools


def alloc_map(rows):
    return {(a["ad_variant_id"], a["scope"]["scope_id"]): float(a["allocation_usd"]) for a in rows}


def primary_value(request, spec, cell):
    if request.objective == "max_confirmed_outcomes":
        return cell.outcomes or 0
    if request.objective == "net_value":
        value = value_per_outcome(request, spec or Spec(), cell.ad_id)
        return (cell.outcomes or 0) * value - cell.spend
    return cell.cost_per_outcome or 0


def other_refs(tools, request, refs):
    """Count cited deliveries, scopes, ads, tests and video segments that exist by as_of."""
    groups = {}
    for ref in refs:
        kind = ref.split("_")[0]
        if kind in ("outcome-report", "secondary-report", "ad-limit", "case"):
            continue
        groups.setdefault(kind, [0, 0])
        if kind == "delivery":
            row = tools.deliveries.get(ref)
            found = bool(row) and row["delivery_date"] <= request.as_of
        elif kind == "scope":
            found = ref in tools.scopes
        elif kind == "ad":
            found = ref in tools.ads
        elif kind == "ab-test":
            found = bool(tools.comparisons(
                {r["delivery_id"] for r in tools._tests.get((ref,), [])}, request.as_of))
        else:
            found = any(s["segment_report_id"] == ref
                        for d in tools.deliveries for s in tools.video_segments(d, request.as_of))
        groups[kind][0] += found
        groups[kind][1] += 1
    return groups


def score_case(tools, request, expected, spec=None):
    plan = allocate(tools, request, spec)
    want = alloc_map(json.loads(expected["allocations_json"]))
    got = {(ad, scope): usd for ad, scope, usd in plan.allocations}
    want_metrics = {(m["ad_variant_id"], m["scope"]["scope_id"]): m
                    for m in json.loads(expected["decision_metrics_json"])}
    cells = {(c.ad_id, c.scope_id): c for c in plan.cells}
    checked = wrong = 0
    for key, metric in want_metrics.items():
        cell = cells.get(key)
        rate = metric["secondary"]["value"]
        checked += 1
        if cell is None or (rate is None) != (cell.rate is None) or (
                rate is not None and abs(rate - cell.rate) > 0.02):
            wrong += 1
    primary_checked = primary_wrong = 0
    for key, metric in want_metrics.items():
        value = metric["primary"]["value"]
        if key not in cells or value is None:
            continue
        primary_checked += 1
        primary_wrong += abs(primary_value(request, spec, cells[key]) - value) > 0.02
    refs = [r["source_id"] for r in json.loads(expected["evidence_refs_json"])]
    want_refs = {r for r in refs
                 if r.startswith(("outcome-report", "secondary-report", "ad-limit"))}
    got_refs = {i for c in plan.cells for i in c.outcome_ids + c.secondary_ids}
    got_refs |= {row["limit_id"] for row in plan.limits.values()}
    want_tests = {c["comparison_id"] for c in json.loads(expected["comparisons_json"])
                  if c["status"] == "analyzed"}
    delivery_ids = {d for c in plan.cells for d in c.delivery_ids}
    found_tests = set(tools.comparisons(delivery_ids, request.as_of))
    return {
        "allocation_ok": got == want,
        "unallocated_ok": abs(plan.unallocated - float(expected["unallocated_budget_usd"])) < 0.01,
        "metrics_checked": checked, "metrics_wrong": wrong,
        "refs_expected": len(want_refs), "refs_found": len(want_refs & got_refs),
        "primary_checked": primary_checked, "primary_wrong": primary_wrong,
        "tests_expected": len(want_tests), "tests_found": len(want_tests & found_tests),
        "other": other_refs(tools, request, refs),
        "want": want, "got": got, "plan": plan,
    }


def main():
    tools = Tools()
    with open(tools.root / "sample_output.csv", newline="", encoding="utf-8") as handle:
        expected = {r["case_id"]: r for r in csv.DictReader(handle)}
    results = {r.case_id: score_case(tools, r, expected[r.case_id])
               for r in tools.requests("sample_marketing_requests.csv")}
    total = len(results)
    add = lambda k: sum(r[k] for r in results.values())
    print(f"allocations exact : {add('allocation_ok')}/{total}")
    print(f"unallocated exact : {add('unallocated_ok')}/{total}")
    print(f"secondary metrics : {add('metrics_checked') - add('metrics_wrong')}/{add('metrics_checked')}")
    print(f"primary metrics   : {add('primary_checked') - add('primary_wrong')}/{add('primary_checked')}")
    print(f"report/limit recall: {add('refs_found')}/{add('refs_expected')}")
    print(f"analyzed tests    : {add('tests_found')}/{add('tests_expected')}")
    other = {}
    for r in results.values():
        for kind, (found, want) in r["other"].items():
            total_kind = other.setdefault(kind, [0, 0])
            total_kind[0] += found
            total_kind[1] += want
    print("other citations retrievable:", {k: f"{a}/{b}" for k, (a, b) in other.items()})
    if "-v" in sys.argv:
        for case_id, r in results.items():
            if not r["allocation_ok"]:
                print(f"\n{case_id}\n  want {r['want']}\n  got  {r['got']}")


if __name__ == "__main__":
    main()
