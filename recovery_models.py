"""Snapshot-based outcome models and rolling-origin recovery validation."""

import datetime as dt, math, statistics, json, hashlib, os
from pathlib import Path
from common import require

REASONS = ("Authorization", "Documentation", "Eligibility", "Underpayment")
SPECIALTIES = (
    "Physical therapy",
    "Rehabilitation",
    "Sports medicine",
    "Orthopedics",
    "Unclassified",
)
STAGES = ("Investigate", "Review", "Approved", "Filed")


def features(c, day):
    require(
        c["reason"] in REASONS
        and c["state"] in STAGES
        and c["specialty"] in SPECIALTIES
    )
    days = (dt.date.fromisoformat(c["due"]) - day).days
    require(
        type(c["paid"]) == type(c["amount"]) == int and 0 <= c["paid"] < c["amount"]
    )
    return [
        math.log1p(c["amount"] - c["paid"]) / 15,
        c["paid"] / c["amount"],
        max(-1, min(1, days / 60)),
    ] + [
        int(c[k] == v)
        for k, opts in (
            ("reason", REASONS),
            ("state", STAGES),
            ("specialty", SPECIALTIES),
        )
        for v in opts
    ]


def predict(model, x):
    for i, layer in enumerate(model["layers"]):
        x = [
            b + sum(a * w for a, w in zip(x, weights, strict=True))
            for b, weights in zip(layer["bias"], layer["weight"], strict=True)
        ]
        x = (
            [max(0, v) for v in x]
            if i < 2
            else [1 / (1 + math.exp(-max(-50, min(50, v)))) for v in x]
        )
    require(len(x) == 3 and all(math.isfinite(v) for v in x))
    return x


def load(tenant, today):
    try:
        path = Path(os.environ["MEDOPS_AI_DIR"]) / "outcomes.json"
        data = path.read_bytes()
        require(hashlib.sha256(data).hexdigest() == os.environ["MEDOPS_OUTCOME_DIGEST"])
        model = json.loads(data)
        require(
            model["kind"] == "recovery-v1"
            and model["tenant"] == tenant
            and model["approved_for_evaluation"]
            and not model["synthetic"]
        )
        require(
            dt.date.fromisoformat(model["through"])
            <= today
            < dt.date.fromisoformat(model["expires"])
        )
        require(os.getenv("MEDOPS_OUTCOME_APPROVED") == "yes")
        return model
    except (OSError, KeyError, ValueError, TypeError):
        return None


def forecast(values):
    require(len(values) >= 12)
    funcs = {
        "Last month": lambda v: v[-1],
        "Three-month mean": lambda v: round(statistics.mean(v[-3:])),
        "Six-month median": lambda v: round(statistics.median(v[-6:])),
        "Weighted average": lambda v: round(
            sum(w * x for w, x in zip((1, 2, 3), v[-3:])) / 6
        ),
    }
    start = max(6, len(values) - 18)
    split = (start + len(values)) // 2

    def errors(fn, a, b):
        return [abs(fn(values[:i]) - values[i]) for i in range(a, b)]

    candidates = {
        key: round(statistics.mean(errors(fn, start, split)))
        for key, fn in funcs.items()
    }
    best = min(candidates, key=candidates.get)
    err = errors(funcs[best], split, len(values))
    baseline = errors(funcs["Three-month mean"], split, len(values))
    mae = round(statistics.mean(err))
    return dict(
        method=best,
        estimate=funcs[best](values),
        mae=mae,
        baseline=round(statistics.mean(baseline)),
        holdout=len(err),
        selection=candidates,
    )


def assess(items, t):
    totals = {}
    for c in items:
        for p in c.get("postings", []):
            for k, sign in (("day", 1), ("reversed", -1)):
                if p.get(k):
                    day = dt.date.fromisoformat(p[k])
                    m = day.year * 12 + day.month - 1
                    if m < t.year * 12 + t.month - 1:
                        totals[m] = totals.get(m, 0) + sign * p["cents"]
    end = t.year * 12 + t.month - 1
    if not all(i in totals for i in range(end - 12, end)):
        return None
    return forecast(
        [
            totals[i]
            for i in range(max(end - 36, min(totals)), end)
            if all(j in totals for j in range(i, end))
        ]
    )
