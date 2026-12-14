"""Pre-filing denial risk, separated from payment prediction. Aggregate counts only."""

from collections import defaultdict
from datetime import date
from common import require
from cms_v28 import digest

FLAGS = ("authorization_missing", "documentation_missing", "eligibility_mismatch")


def mask(features):
    require(
        set(features) == set(FLAGS) and all(type(x) is bool for x in features.values())
    )
    return sum(int(features[k]) << i for i, k in enumerate(FLAGS))


def cell(local, pooled):
    # One shared estimate for API requests and vectorized Lab validation.
    n, d = local
    if n < 25:
        n, d = pooled
    require(type(n) is int and type(d) is int and 0 <= d <= n)
    return ((d + 1) / (n + 2) if n >= 25 else None, n)


def table(counts):
    pool = [
        [sum(group[i][k] for group in counts.values()) for k in range(2)]
        for i in range(8)
    ]
    return {
        key: [cell(v, pool[i]) for i, v in enumerate(vals)]
        for key, vals in counts.items()
    }


def predict(model, payer, specialty, features):
    key = digest([payer, specialty])
    index = mask(features)
    prob, n = model["cells"][key][index] if key in model["cells"] else (None, 0)
    require(prob is None or 0 <= prob <= 1)
    return dict(
        probability=prob,
        support=n,
        review=prob is None or prob >= 0.5,
        reasons=[k for k in FLAGS if features[k]],
        version=model["version"],
        shadow=True,
    )


def metrics(tp, fp, fn, total):
    return dict(
        tp=tp,
        fp=fp,
        fn=fn,
        n=total,
        recall=tp / (tp + fn) if tp + fn else None,
        precision=tp / (tp + fp) if tp + fp else None,
    )


def train(rows, cutoff, as_of):
    """Require adjudication before cutoff for training. Discard straddling claims."""
    split = date.fromisoformat(cutoff)
    end = date.fromisoformat(as_of)
    require(split < end <= date.today())
    seen = set()
    counts = defaultdict(lambda: [[0, 0] for _ in range(8)])
    hold = []
    for r in rows:
        require(r["id"] and r["id"] not in seen and type(r["denied"]) is bool)
        seen.add(r["id"])
        x, submitted, y = [
            date.fromisoformat(r[k]) for k in ("observed", "filed", "adjudicated")
        ]
        require(x < submitted <= y <= end)
        i = mask(r["features"])
        if y < split:
            c = counts[digest([r["payer"], r["specialty"]])][i]
            c[0] += 1
            c[1] += int(r["denied"])
        elif x >= split:
            hold.append(r)
    require(counts and hold)
    model = dict(cells=table(counts), cutoff=cutoff)
    model["version"] = digest(model)
    tp = fp = fn = unknown = 0
    errors = []
    for r in hold:
        p = predict(model, r["payer"], r["specialty"], r["features"])["probability"]
        if p is None:
            unknown += 1
            fn += int(r["denied"])
            continue
        errors.append((p - int(r["denied"])) ** 2)
        tp += int(p >= 0.5 and r["denied"])
        fp += int(p >= 0.5 and not r["denied"])
        fn += int(p < 0.5 and r["denied"])
    require(errors)
    model["validation"] = dict(
        **metrics(tp, fp, fn, len(hold)),
        abstained=unknown,
        brier=sum(errors) / len(errors),
        through=as_of
    )
    return model


if __name__ == "__main__":
    import json, sys, os

    os.umask(0o077)
    source, cutoff, as_of, destination = sys.argv[1:]
    with open(source) as f:
        model = train((json.loads(line) for line in f), cutoff, as_of)
    with open(destination, "x") as f:
        json.dump(model, f, allow_nan=False)
    print(json.dumps(model["validation"]))
