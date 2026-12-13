"""Review routing from observable evidence. Reference labels are for evaluation only."""

from collections import Counter
import datetime as dt
from common import require
from cms_v28 import digest
import pop_data, pop_engine


def prioritize(q):
    support = {x["source"] for x in q["evidence"] if x["direction"] == "support"}
    if q["kind"] == "Discovery":
        return len(support) >= 2 and not q["conflict"]
    return q["conflict"] and not q["prior_years"] and not support


def score(queue, labels):
    counts = Counter()
    for q in queue:
        high = prioritize(q)
        correct = (q["target"] in labels[q["member"]]) == (q["kind"] == "Discovery")
        counts["total"] += 1
        counts["correct"] += int(correct)
        counts["priority"] += int(high)
        counts["priority_correct"] += int(correct and high)
    return {k: counts[k] for k in ("total", "correct", "priority", "priority_correct")}


def timeline(key, ctx):
    events = []
    for h in ctx["history"]:
        events.append(
            dict(
                day=str(h["year"]) + "-12-31",
                kind="Year summary",
                recorded=h["categories"],
                raf=h["raf"],
            )
        )
    for s in ctx["signals"]:
        events.append(
            dict(
                day=s["day"],
                kind=s["source"],
                direction=s["direction"],
                category=s["target"],
                ref=s["ref"],
            )
        )
    for i in range(ctx["visits"]):
        month = 1 + i % ctx["months"]
        events.append(
            dict(day=f"2026-{month:02d}-{1+i%27:02d}", kind="Visit", ref=f"{key}-V{i}")
        )
    return sorted(events, key=lambda e: e["day"])


def holdout(seeds=range(501, 511)):
    # No tuning on the test cases. Training, calibration and demo use seeds 11–14.
    _, template = pop_data.demo()
    seen = set()
    reports = []
    for seed in seeds:
        require(seed >= 100 and seed not in seen)
        seen.add(seed)
        cases = list(pop_data.sample(500, seed))
        plan = pop_data.make_plan(cases, 2026)
        packet = pop_data.bundle(
            plan,
            {r["id"]: r["context"] for r in cases},
            template["model"],
            template["validation"],
            True,
            "SIM-Only",
            50,
        )
        result = pop_engine.analyze(plan, packet)
        outputs = result["queue"]
        labels = {r["id"]: r["validated"] for r in cases}
        reports.append(
            dict(
                seed=seed,
                members=len(labels),
                hash=digest(outputs),
                **score(outputs, labels),
            )
        )
    return dict(
        synthetic=True,
        cohorts=reports,
        totals={
            k: sum(r[k] for r in reports)
            for k in ("members", "total", "correct", "priority", "priority_correct")
        },
    )
