"""Offline pilot outcome review. Use pseudonymous rows outside the repository."""

import csv, datetime as dt, json, math, re, sys
from collections import defaultdict
from common import require

FIELDS = "case_key route arm assigned observed eligible_cents net_cents labor_minutes extra_cost_cents duplicate missed_deadline unexplained_cents".split()


def score(rows, as_of):
    seen = set()
    buckets = defaultdict(lambda: {"assisted": [], "usual": []})
    exceptions = 0
    pending = 0
    for r in rows:
        require(set(r) == set(FIELDS) and r["arm"] in ("assisted", "usual"))
        require(
            all(
                re.fullmatch("[A-Za-z0-9_-]{1,80}", r[k]) for k in ("route", "case_key")
            )
        )
        require(r["case_key"] not in seen, "Duplicate case key")
        seen.add(r["case_key"])
        start = dt.date.fromisoformat(r["assigned"])
        end = dt.date.fromisoformat(r["observed"])
        require(start <= end <= as_of)
        v = {k: int(r[k]) for k in FIELDS[5:]}
        require(0 <= v["net_cents"] <= v["eligible_cents"] and v["eligible_cents"] > 0)
        require(
            min(v.values()) >= 0 and v["duplicate"] <= 1 and v["missed_deadline"] <= 1
        )
        exceptions += int(
            any(v[k] for k in ("duplicate", "missed_deadline", "unexplained_cents"))
        )
        if (end - start).days != 90:
            pending += 1
            continue
        buckets[r["route"]][r["arm"]].append(v)
    results = {}
    for key, arms in buckets.items():
        result = {name: len(items) for name, items in arms.items()}
        n = len(arms["assisted"])
        if min(result.values()) > 0:

            def mean(group, metric):
                return sum(x[metric] for x in group) / len(group)

            def diff(metric):
                return mean(arms["assisted"], metric) - mean(arms["usual"], metric)

            result.update(
                net_gain_cents=round(
                    n * (diff("net_cents") - diff("extra_cost_cents"))
                ),
                minutes_saved=round(-n * diff("labor_minutes")),
                eligible_difference_per_case=round(diff("eligible_cents")),
                zero_event_upper_95_pct=(
                    round(100 * (1 - math.pow(0.05, 1 / n)), 4)
                    if exceptions == 0
                    else None
                ),
            )
        results[key] = result
    decision = "HOLD"
    if (
        results
        and not pending
        and not exceptions
        and all(
            min(x["assisted"], x["usual"]) >= 100 and x["net_gain_cents"] > 0
            for x in results.values()
        )
    ):
        decision = "REVIEW ONLY"
    return dict(
        decision=decision,
        exceptions=exceptions,
        outside_window=pending,
        cases=len(seen),
        routes=results,
    )


if __name__ == "__main__":
    try:
        with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
            report = score(csv.DictReader(f), dt.datetime.now(dt.timezone.utc).date())
    except Exception:
        print('{"decision":"HOLD","reason":"Input missing or invalid"}')
        raise SystemExit(2)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["decision"] == "REVIEW ONLY" else 2)
