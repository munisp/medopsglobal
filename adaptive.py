"""Missing-evidence fallback, drift guard and review selection."""

from collections import Counter, defaultdict
from common import require


def bucket(x, k):
    return f"{k}/{int(any(k in h['categories'] for h in x['history']))}/{int(x['visits']>=4)}"


def supports(x):
    return sum(s["direction"] == "support" for s in x["signals"])


def fallback(model, x, k):
    cell = model.get("claims", {}).get(bucket(x, k))
    if cell:
        hits, n = cell
        require(0 <= hits <= n and n >= 40)
        return (hits + 1) / (n + 2)


def monitor(model, validation, context):
    density = sum(supports(x) for x in context.values()) / len(context)
    reference = model.get("support_density")
    drift = round(density / reference, 4) if reference else None
    mode = "graph"
    if (
        validation["brier"] >= validation["baseline_brier"]
        or not density
        or drift is not None
        and not 0.7 <= drift <= 1.4
    ):
        v = validation.get("claims_only", {})
        mode = (
            "claims"
            if v.get("pairs", 0) >= 100 and v["brier"] < v["baseline_brier"]
            else "hold"
        )
    if drift is None and mode == "graph":
        mode = "unmonitored"
    return dict(
        mode=mode,
        evidence_per_member=round(density, 3),
        density_ratio=drift,
        reference_density=reference,
    )


def optimize(queue, budget, policy):
    # Mandatory conflict floor followed by benefit per cent, de-duplicated by chart.
    groups = defaultdict(list)
    for q in queue:
        groups[q["member"]].append(q)
    cost = {k: v[0]["cost"] for k, v in groups.items()}
    floor = policy["conflict_minimum"]
    limit = policy["cost_cents"]
    weight = policy["discovery_percent"]
    require(
        all(type(i) == int for i in (floor, limit, weight, budget))
        and 0 <= floor <= budget <= 1000
        and 0 <= weight <= 100
        and limit >= 0
    )
    conflicts = {
        k for k, v in groups.items() if any(x["kind"] == "Integrity" for x in v)
    }
    chosen = sorted(conflicts, key=lambda k: (cost[k], k))[:floor]
    remaining = limit - sum(cost[k] for k in chosen)
    require(
        len(chosen) == floor and remaining >= 0,
        "Infeasible mandatory conflict coverage",
    )

    def benefit(k):
        return sum(
            (q["probability"] * weight if q["kind"] == "Discovery" else 100 - weight)
            for q in groups[k]
        )

    for k in sorted(
        set(groups) - set(chosen), key=lambda k: (-benefit(k) / cost[k], k)
    ):
        if len(chosen) >= budget:
            break
        if cost[k] <= remaining and benefit(k) > 0:
            chosen.append(k)
            remaining -= cost[k]
    return chosen


def selection(queue, budget, policy):
    if policy is None:
        return list(dict.fromkeys(x["member"] for x in queue))[:budget]
    return optimize(queue, budget, policy)
