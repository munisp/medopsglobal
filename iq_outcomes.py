"""Offline outcome preparation. Only reviewed aggregate results belong in the application."""

import argparse, datetime as dt, json, os, math
from collections import defaultdict, Counter
from pathlib import Path
from common import require
import analytic_lab as lab
from cms_v28 import digest


def benchmark(rows):
    totals = defaultdict(Counter)
    seen = set()
    for row in rows:
        key = (row["organization"], row["specialty"])
        require(all(key) and key not in seen)
        seen.add(key)
        n, b, p = (row[k] for k in ("n", "billed", "paid"))
        require(
            all(type(x) is int for x in (n, b, p)) and n > 0 and b > 0 and 0 <= p <= b
        )
        totals[key[1]].update(n=n, billed=b, paid=p, organizations=1)
    return [
        dict(specialty=k, **v)
        for k, v in sorted(totals.items())
        if v["n"] >= 11 and v["organizations"] >= 3
    ]


def comparison(rows):
    # Compare reference and submitted probabilities against adjudicated outcomes.
    seen = set()
    groups = defaultdict(list)
    for r in rows:
        require(
            r["member"]
            and r["member"] not in seen
            and r["group"]
            and type(r["outcome"]) is bool
        )
        seen.add(r["member"])
        require(
            all(
                type(r[k]) in (int, float) and 0 <= r[k] <= 1
                for k in ("prediction", "reference")
            )
        )
        groups[r["group"]].append(r)
    require(groups)
    result = []
    for label, g in sorted(groups.items()):
        n = len(g)
        positives = sum(r["outcome"] for r in g)
        require(n >= 100 and min(positives, n - positives) >= 11)

        def brier(k):
            return sum((r[k] - r["outcome"]) ** 2 for r in g) / n

        loss, ref = brier("prediction"), brier("reference")
        gap = abs(sum(r["prediction"] for r in g) - positives) / n
        result.append(
            dict(
                group=label,
                n=n,
                brier=loss,
                baseline=ref,
                calibration_error=gap,
                better=loss < ref,
            )
        )
    return result


def backtest(params, periods):
    """Estimate residual offsets on earlier periods and lock them before evaluating later periods."""
    require(len(periods) >= 6)
    errors = []
    last = None
    for row in periods:
        day = dt.date.fromisoformat(row["start"])
        require(last is None or (day - last).days >= 90)
        last = day
        require(
            type(row["net_cents"]) is int
            and type(row["ending_backlog"]) is int
            and row["ending_backlog"] >= 0
        )
        assumptions = row["assumptions"]
        forecast = lab.cashflow(assumptions)
        errors.append(
            [
                row["net_cents"] - forecast["net_cents"][1],
                row["ending_backlog"] - forecast["backlog"][1],
            ]
        )
    split = len(errors) // 2
    out = dict(
        start=periods[0]["start"],
        end=str(last + dt.timedelta(days=89)),
        train=split,
        holdout=len(errors) - split,
        model=digest(params),
    )
    for i, key in enumerate(["net_cents", "backlog"]):
        bias = round(sum(e[i] for e in errors[:split]) / split)
        residuals = [e[i] for e in errors[split:]]
        before = sum(abs(v) for v in residuals) / len(residuals)
        after = sum(abs(v - bias) for v in residuals) / len(residuals)
        out[key] = dict(
            offset=bias, baseline_mae=before, mae=after, accepted=after <= before
        )
    return out


def adjust(result, report):
    if not report:
        return result
    for key in ("net_cents", "backlog"):
        m = report[key]
        if m["accepted"] and m["mae"] <= m["baseline_mae"]:
            require(type(m["offset"]) is int)
            values = [v + m["offset"] for v in result[key]]
            result[key] = [max(0, v) for v in values] if key == "backlog" else values
            result["trajectory"][-1]["net" if key == "net_cents" else key] = result[
                key
            ][1]
    return result


def transitions(rows):
    """Fixed interval transition matrix and independent follow-up evaluation."""
    counts = defaultdict(Counter)
    seen = set()
    test = []
    require(rows)
    days = rows[0]["days"]
    require(type(days) is int and 1 <= days <= 365)
    for r in rows:
        a, b = r["initial"], r["next"]
        require(
            all(isinstance(x, str) and 0 < len(x) <= 50 for x in [a, b])
            and r["member"]
            and r["member"] not in seen
            and r["days"] == days
        )
        seen.add(r["member"])
        if r["split"] == "train":
            counts[a][b] += 1
        else:
            require(r["split"] == "holdout")
            test.append((a, b))
    states = sorted(counts)
    require(2 <= len(states) <= 12 and len(test) >= 100)
    totals = Counter()
    matrix = []
    for a in states:
        v = counts[a]
        require(set(v) <= set(states) and min(v.values()) >= 11 and v.total() >= 50)
        totals.update(v)
        matrix.append([v[b] / v.total() for b in states])
    require(all(sum(i == s for i, j in test) >= 11 for s in states))
    baseline = [totals[s] / totals.total() for s in states]

    def loss(probs, b):
        return sum((x - int(s == b)) ** 2 for s, x in zip(states, probs))

    require(all(a in counts and b in counts for a, b in test))
    return dict(
        states=states,
        matrix=matrix,
        days=days,
        holdout=len(test),
        brier=sum(loss(matrix[states.index(a)], b) for a, b in test) / len(test),
        baseline=sum(loss(baseline, b) for a, b in test) / len(test),
    )


def project(model, initial, steps):
    names = model["states"]
    require(
        type(steps) is int
        and 1 <= steps <= 12
        and set(initial) == set(names)
        and all(type(v) is int and 11 <= v <= 10**8 for v in initial.values())
    )
    require(0 <= model["brier"] < model["baseline"] and model["holdout"] >= 100)
    matrix = model["matrix"]
    require(
        len(matrix) == len(names)
        and all(
            len(row) == len(names)
            and all(0 <= x <= 1 for x in row)
            and math.isclose(sum(row), 1)
            for row in matrix
        )
    )
    v = list(map(initial.get, names))
    timeline = []
    for i in range(steps):
        v = [sum(x * y for x, y in zip(v, col)) for col in zip(*matrix)]
        timeline.append(
            dict(
                day=(i + 1) * model["days"],
                expected={k: round(x, 2) for k, x in zip(names, v)},
            )
        )
    return timeline


def networks(claims):
    """Connected components of claims and posted payment identifiers."""
    parent = {}

    def root(k):
        while k != parent[k]:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    links = {}
    for r in claims:
        key = r["id"]
        parent[key] = key
        for p in r.get("postings", []):
            if p.get("reversed"):
                continue
            for field in ("ref", "trace", "deposit"):
                if p.get(field):
                    edge = (field, r["payer"], p[field])
                    parent[root(key)] = root(links.setdefault(edge, key))
    sets = defaultdict(list)
    for r in claims:
        sets[root(r["id"])].append(r)
    return [
        dict(
            claims=len(g),
            providers=len({r["provider"] for r in g if r.get("provider")}),
            owners=len({r["owner"] for r in g}),
            paid_cents=sum(r["paid"] for r in g),
            examples=[r["name"] for r in g[:5]],
        )
        for g in sorted(sets.values(), key=len, reverse=True)
        if len(g) > 1
    ][:25]


def prepare(data):
    model = transitions(data["transitions"])
    project(model, data["initial"], 1)
    return dict(
        peers=benchmark(data["peers"]),
        comparison=comparison(data["validation"]),
        calibration=backtest(data["twin"], data["periods"]),
        twin=data["twin"],
        trajectory=dict(model=model, initial=data["initial"]),
        source_digest=digest(data),
    )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    a = parser.parse_args()
    result = prepare(json.loads(a.source.read_bytes()))
    with a.output.open("x") as f:
        json.dump(result, f, allow_nan=False, indent=2)
