"""Federated rounds, controlled comparisons, capacity and financial simulations."""

from common import require
from cms_v28 import digest
from math import exp, sqrt, isfinite
from statistics import mean, stdev
import random, os, argparse, json
from pathlib import Path
from readiness_ai import distance
from collections import Counter, defaultdict

VERSION = "payment-conflict-logit-v1"


def features(c):
    return [
        1.0,
        float(c["reason"] == "Underpayment"),
        float(c["amount"] >= 300000),
        float(bool(c.get("proof"))),
        float(c["paid"] > 0),
    ]


def predict(weights, x):
    return 1 / (
        1 + exp(-max(-30, min(30, sum(a * b for a, b in zip(weights, x, strict=True)))))
    )


def local(rows, base, site):
    # One local gradient step on reviewed cases. Only a bounded vector leaves the site.
    require(len(base) == 5 and all(isfinite(v) and abs(v) <= 20 for v in base))
    diff = [0.0] * 5
    n = pos = 0
    for row in rows:
        x = features(row)
        y = row["confirmed"]
        require(type(y) is bool and 0 <= row["paid"] <= row["amount"])
        residual = int(y) - predict(base, x)
        for i, val in enumerate(x):
            diff[i] += val * residual
        n += 1
        pos += y
    require(n >= 50 and min(pos, n - pos) >= 11)
    return dict(
        site=site,
        n=n,
        model=VERSION,
        parent=digest(base),
        delta=[round(v / n, 8) for v in diff],
    )


def aggregate(updates, base):
    require(len(updates) >= 3 and len({u["site"] for u in updates}) == len(updates))
    for u in updates:
        require(
            u["model"] == VERSION
            and u["parent"] == digest(base)
            and type(u["n"]) == int
            and 50 <= u["n"] <= 10**8
            and len(u["delta"]) == 5
            and all(isfinite(x) and abs(x) <= 1 for x in u["delta"])
        )
    total = sum(u["n"] for u in updates)
    w = [
        round(b + sum(u["delta"][i] * u["n"] for u in updates) / total, 8)
        for i, b in enumerate(base)
    ]
    return dict(
        model=VERSION, weights=w, version=digest(w), sites=len(updates), rows=total
    )


def validation(rows, w):
    loss = ref = n = pos = 0
    for row in rows:
        y = row["confirmed"]
        require(type(y) is bool)
        loss += (predict(w, features(row)) - y) ** 2
        n += 1
        pos += y
    require(n >= 100 and min(pos, n - pos) >= 11)
    return dict(
        pairs=n, brier=round(loss / n, 6), baseline=round(pos / n * (1 - pos / n), 6)
    )


def explain(w, c):
    x = features(c)
    names = ["Base", "Underpayment", "High amount", "Proof recorded", "Partial receipt"]
    return dict(
        claim=c["name"],
        probability=round(predict(w, x), 4),
        log_odds={names[i]: round(x[i] * v, 4) for i, v in enumerate(w)},
    )


def impact(units):
    # Independent units, three complete periods. Difference in changes with a placebo period.
    groups = [[], []]
    placebo = [[], []]
    seen = set()
    for u in units:
        i = u["treated"]
        require(
            type(i) is bool
            and u["unit"] not in seen
            and all(0 <= u[k] <= 1 for k in ("before", "after", "earlier"))
        )
        seen.add(u["unit"])
        groups[i].append(u["after"] - u["before"])
        placebo[i].append(u["before"] - u["earlier"])
    require(min(map(len, groups)) >= 20)

    def contrast(g):
        return (mean(g[1]) - mean(g[0])) * 100, 196 * sqrt(
            sum(stdev(x) ** 2 / len(x) for x in g)
        )

    change, margin = contrast(groups)
    pre, limit = contrast(placebo)
    return dict(
        units=len(seen),
        effect_pp=round(change, 2),
        lower=round(change - margin, 2),
        upper=round(change + margin, 2),
        pretrend_pp=round(pre, 2),
        caution=abs(pre) > limit,
    )


def access(data):
    # Greedy assignment by distance, no household coordinates.
    sites = data["sites"]
    cells = data["cells"]
    require(
        1 <= len(cells) <= 5000 and 1 <= len(sites) <= 100 and 0 < data["radius"] <= 500
    )
    for a, b, n in cells + sites:
        require(-90 <= a <= 90 and -180 <= b <= 180 and type(n) is int and n >= 0)
    require(
        all(
            v >= 11 and type(a) == type(b) == int and a < 90 and b < 180
            for a, b, v in cells
        )
    )
    capacity = [s[2] for s in sites]
    demand = [c[2] for c in cells]
    km = served = 0
    edges = sorted(
        (distance((a + 0.5, b + 0.5), s[:2]), i, j)
        for i, (a, b, n) in enumerate(cells)
        for j, s in enumerate(sites)
    )
    for d, i, j in edges:
        if d > data["radius"]:
            break
        q = min(demand[i], capacity[j])
        demand[i] -= q
        capacity[j] -= q
        km += q * d
        served += q
    return dict(
        served=served,
        unserved=sum(demand),
        mean_km=round(km / served, 2) if served else None,
        available=sum(capacity),
        radius=data["radius"],
    )


def cashflow(params, days=90, paths=300, seed=71):
    # Common random numbers permit paired scenario comparisons.
    import numpy as np

    rng = np.random.default_rng(seed)
    required = dict(
        staff=(0, 1000),
        daily_capacity=(1, 500),
        inflow=(0, 100000),
        backlog=(0, 10**7),
        denial_bps=(0, 10000),
        appeal_bps=(0, 10000),
        allowed=(1, 10**7),
        cost=(0, 10**7),
        salary=(0, 10**7),
        lag=(0, 90),
    )
    require(set(params) == set(required) and 1 <= days <= 365 and 1 <= paths <= 2000)
    for key, (lo, hi) in required.items():
        require(
            type(params[key]) is int and lo <= params[key] <= hi, key + " out of range"
        )
    p = params
    q = np.full(paths, p["backlog"], dtype="int64")
    net = np.zeros(paths, dtype="int64")
    receipts = np.zeros((days + 121, paths), dtype="int64")
    rejected = np.zeros_like(net)
    billed = np.zeros_like(net)
    trajectory = []
    for t in range(days):
        q += rng.poisson(p["inflow"], paths)
        done = np.minimum(q, p["staff"] * p["daily_capacity"])
        q -= done
        den = rng.binomial(done, p["denial_bps"] / 10000)
        recovered = rng.binomial(den, p["appeal_bps"] / 10000)
        receipts[t + p["lag"]] += (done - den) * p["allowed"]
        receipts[t + p["lag"] + 30] += recovered * p["allowed"]
        net += receipts[t] - p["salary"] * p["staff"] - done * p["cost"]
        rejected += den - recovered
        billed += done
        if (t + 1) % 10 == 0 or t + 1 == days:
            trajectory.append(
                dict(day=t + 1, net=int(np.median(net)), backlog=int(np.median(q)))
            )

    def bands(v):
        return [int(i) for i in np.quantile(v, [0.1, 0.5, 0.9])]

    return dict(
        net_cents=bands(net),
        backlog=bands(q),
        unresolved=bands(rejected),
        processed=bands(billed),
        pending_cents=bands(receipts[days:].sum(axis=0)),
        trajectory=trajectory,
        paths=paths,
        days=days,
    )


def survival(items, today):
    from datetime import date

    counts = defaultdict(Counter)
    for c in items:
        if not c.get("opened"):
            continue
        start = date.fromisoformat(c["opened"])
        days = [
            date.fromisoformat(p["day"])
            for p in c.get("postings", [])
            if not p.get("reversed")
            and p.get("cents", 0) > 0
            and start <= date.fromisoformat(p["day"]) <= today
        ]
        if start <= today:
            counts[((min(days) if days else today) - start).days][bool(days)] += 1
    risk = sum(sum(c.values()) for c in counts.values())
    curve = []
    surv = 1
    for day, c in sorted(counts.items()):
        surv *= 1 - c[True] / risk
        if c[True]:
            curve.append(
                dict(day=day, at_risk=risk, paid_pct=round(100 * (1 - surv), 2))
            )
        risk -= sum(c.values())
    return curve


def demo():
    rng = random.Random(512)

    def cases(n):
        for _ in range(n):
            flag = rng.random() < 0.35
            yield dict(
                amount=rng.randint(400, 6500) * 100,
                paid=0,
                reason="Underpayment" if flag else "Eligibility",
                confirmed=rng.random() < (0.8 if flag else 0.12),
            )

    w = [0.0] * 5
    sites = [list(cases(300)) for i in range(3)]
    for _ in range(20):
        fed = aggregate([local(rows, w, str(i)) for i, rows in enumerate(sites)], w)
        w = fed["weights"]
    fed["validation"] = validation(cases(400), w)
    units = []
    for i in range(100):
        pre = rng.uniform(0.25, 0.6)
        units.append(
            dict(
                unit=i,
                treated=i % 2 == 0,
                earlier=pre + rng.uniform(-0.03, 0.03),
                before=pre,
                after=pre + rng.uniform(-0.06, 0.06) + 0.045 * (i % 2 == 0),
            )
        )
    from iq_outcomes import transitions

    rows = []
    states = ["Stable", "Higher need"]
    for split in ("train", "holdout"):
        for i, state in enumerate(states):
            for _ in range(200):
                rows.append(
                    dict(
                        member=str(len(rows)),
                        split=split,
                        days=90,
                        initial=state,
                        next=states[int(rng.random() < (0.1, 0.8)[i])],
                    )
                )
    return dict(
        trajectory=dict(
            initial={"Stable": 450, "Higher need": 150}, model=transitions(rows)
        ),
        impact=units,
        federation=fed,
        access=dict(
            sites=[[39, -77, 50], [39, -76, 35]],
            cells=[[38, -77, 60], [39, -77, 80], [40, -76, 55]],
            radius=130,
        ),
        contracts=[
            dict(
                payer="Summit Health",
                volume=250,
                allowed=17500,
                cost=14300,
                collection_bps=8900,
            ),
            dict(
                payer="Union Mutual",
                volume=180,
                allowed=21000,
                cost=17600,
                collection_bps=8100,
            ),
        ],
        peers=[dict(specialty="Unclassified", paid=2300000, billed=5000000, n=195)],
        twin=dict(
            staff=6,
            daily_capacity=18,
            inflow=110,
            backlog=450,
            denial_bps=1600,
            appeal_bps=5000,
            allowed=19000,
            cost=12400,
            salary=31000,
            lag=22,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["local", "aggregate", "validate"])
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    a = parser.parse_args()
    os.umask(0o077)
    d = json.loads(a.source.read_bytes())
    if a.mode == "local":
        result = local(d["rows"], d["base"], d["site"])
    elif a.mode == "aggregate":
        result = aggregate(d["updates"], d["base"])
    else:
        result = validation(d["rows"], d["weights"])
    with a.out.open("x") as f:
        json.dump(result, f, allow_nan=False)
