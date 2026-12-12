#!/usr/bin/env python3
"""Score the deterministic engine against the 37 worked sample plans (no LLM calls)."""
import csv
import json
import sys

from campaign_agent.engine import allocate
from campaign_agent.tools import Tools


def alloc_map(rows):
    return {(a["ad_variant_id"], a["scope"]["scope_id"]): float(a["allocation_usd"]) for a in rows}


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
    want_refs = {r["source_id"] for r in json.loads(expected["evidence_refs_json"])
                 if r["source_id"].startswith(("outcome-report", "secondary-report", "ad-limit"))}
    got_refs = {i for c in plan.cells for i in c.outcome_ids + c.secondary_ids}
    got_refs |= {row["limit_id"] for row in plan.limits.values()}
    return {
        "allocation_ok": got == want,
        "unallocated_ok": abs(plan.unallocated - float(expected["unallocated_budget_usd"])) < 0.01,
        "metrics_checked": checked, "metrics_wrong": wrong,
        "refs_expected": len(want_refs), "refs_found": len(want_refs & got_refs),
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
    print(f"evidence recall   : {add('refs_found')}/{add('refs_expected')}")
    if "-v" in sys.argv:
        for case_id, r in results.items():
            if not r["allocation_ok"]:
                print(f"\n{case_id}\n  want {r['want']}\n  got  {r['got']}")


if __name__ == "__main__":
    main()
