"""Compile coded observations using explicit, externally approved quality definitions."""

import json
from collections import defaultdict, Counter
from common import require, date
from population import token
from specialties import exact, number


def build(doc):
    exact(doc, "start end plan rules observations")
    start, end = date(doc, "start"), date(doc, "end")
    require(start <= end and doc["rules"])
    plan = doc["plan"]
    joined = {m["key"]: m for m in plan["members"]}
    require(len(joined) == len(plan["members"]))
    counts = defaultdict(Counter)
    seen = set()
    for row in doc["observations"]:
        exact(row, "id member day event")
        key = token(row["member"])
        ref = token(row["id"])
        require(
            key in joined and ref not in seen, "Duplicate observation or unknown member"
        )
        seen.add(ref)
        if start <= date(row, "day") <= end:
            counts[key][token(row["event"])] += 1
    for rule in doc["rules"]:
        exact(rule, "measure denominator numerator exclude minimum")
        number(rule, "minimum", 1000, 1)
        for k in ("denominator", "numerator", "exclude"):
            require(isinstance(rule[k], list) and (k == "exclude" or rule[k]))
            require(len({token(x) for x in rule[k]}) == len(rule[k]))
        name = token(rule["measure"])
        for key, m in joined.items():
            vals = counts[key]
            outcomes = m.setdefault("measures", {})
            require(name not in outcomes, "Duplicate measure")
            if not any(vals[x] for x in rule["denominator"]):
                continue
            if any(vals[x] for x in rule["exclude"]):
                outcomes[name] = "Excluded"
            else:
                outcomes[name] = (
                    "Met"
                    if sum(vals[x] for x in rule["numerator"]) >= rule["minimum"]
                    else "Gap"
                )
    return plan


if __name__ == "__main__":
    import sys

    with open(sys.argv[1]) as f:
        print(json.dumps(build(json.load(f)), sort_keys=True))
