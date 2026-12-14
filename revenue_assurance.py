"""Independent chart and measure comparisons. Never an authorization to file."""

from collections import Counter, defaultdict
from cms_v28 import digest
from common import require
from revenue_portfolio import day, ref, number
import iq_qualification


def chart_audit(roster, reviews, minimum=100):
    """Evaluate every enrolled chart, including charts with no model finding."""
    number(minimum, 1)
    groups = defaultdict(Counter)
    require(roster and set(roster) == set(reviews))
    for key, r in roster.items():
        ref(key)
        pair = reviews[key]
        require(len(pair) in (2, 3))
        require(len({ref(x["reviewer"]).casefold() for x in pair}) == len(pair))
        require(all(type(x["positive"]) is bool and ref(x["evidence"]) for x in pair))
        disagreement = pair[0]["positive"] != pair[1]["positive"]
        require(len(pair) == 2 + int(disagreement))
        predicted = r["flagged"]
        require(type(predicted) is bool)
        actual = pair[-1]["positive"]
        group = groups[ref(r["group"])]
        group["disputes"] += int(disagreement)
        group[("t" if predicted == actual else "f") + ("p" if predicted else "n")] += 1
    results = {}
    for group, c in groups.items():
        tp, fp, tn, fn = [c[k] for k in ("tp", "fp", "tn", "fn")]
        n = tp + fp + tn + fn
        results[group] = dict(
            n=n,
            tp=tp,
            tn=tn,
            fp=fp,
            fn=fn,
            disputes=c["disputes"],
            sensitivity=tp / (tp + fn) if tp + fn else None,
            specificity=tn / (tn + fp) if tn + fp else None,
            precision=tp / (tp + fp) if tp + fp else None,
            adequate_sample=n >= minimum and min(tp + fn, tn + fp) >= 11,
        )
    return results


def vendor(actual, reference, scope, today):
    require(scope["tenant"] == actual["tenant"] == reference["tenant"])
    require(
        scope["period"] == actual["period"]
        and scope["segment"] == actual["segment"]
        and scope["plan"] == actual["plan"]
    )
    require(
        scope["versions"] == digest(actual["versions"])
        and day(scope["start"]) <= day(today) < day(scope["expires"])
    )
    require(
        ref(scope["vendor"])
        and ref(scope["certificate_ref"])
        and ref(scope["license_ref"])
    )
    require(scope["measures"] and set(scope["measures"]) == set(reference["measures"]))
    result = iq_qualification.qualify("Quality", actual, reference)
    counts = defaultdict(Counter)
    for member in actual["members"]:
        require(set(member["measures"]) == set(scope["measures"]))
        for code, state in member["measures"].items():
            require(state in ("Met", "Excluded", "Gap"))
            counts[code][state] += 1
    result["counts"] = {k: dict(v) for k, v in counts.items()}
    return result


def assess(panel, chart_reference, quality, quality_reference, scope, today):
    for item in (panel, chart_reference, quality, quality_reference):
        require(item["tenant"] == scope["tenant"])
    require(chart_reference["cohort"] == digest(sorted(panel["roster"])))
    return dict(
        production_approved=False,
        scope=digest(scope),
        chart_groups=chart_audit(
            panel["roster"], chart_reference["reviews"], scope["minimum"]
        ),
        quality=vendor(quality, quality_reference, scope, today),
    )


if __name__ == "__main__":
    import datetime, json, os, sys
    from pathlib import Path
    from revenue_api import verify

    def load(path, key):
        return verify(json.loads(Path(path).read_bytes()), os.environ[key])

    a, b, c, d, e = sys.argv[1:]
    keys = [
        "MEDOPS_IQ_PANEL_KEY",
        "MEDOPS_IQ_REFERENCE_KEY",
        "MEDOPS_IQ_VENDOR_KEY",
        "MEDOPS_IQ_SCOPE_KEY",
    ]
    require(len(set(os.environ[k] for k in keys)) == 4)
    print(
        json.dumps(
            assess(
                load(a, keys[0]),
                load(b, keys[1]),
                load(c, keys[2]),
                load(d, keys[1]),
                load(e, keys[3]),
                str(datetime.date.today()),
            )
        )
    )
