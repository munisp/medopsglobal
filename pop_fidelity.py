"""Compare synthetic and approved aggregate case mix. No individual comparisons."""

import argparse, os, json
from collections import Counter
from itertools import combinations
from pathlib import Path
from common import require
from pop_data import read, emit


def profile(rows):
    counts = Counter()
    n = 0
    for row in rows:
        n += 1
        m, x = row["member"], row["context"]
        counts["stratum/" + x["stratum"]] += 1
        counts[
            "visits/" + ("0" if not x["visits"] else "1-5" if x["visits"] < 6 else "6+")
        ] += 1
        counts["months/" + str(x["months"])] += 1
        counts["current/" + str(min(5, len(m["current"])))] += 1
        counts["history/" + str(min(5, len(m["prior"])))] += 1
        counts["overlap/" + str(min(5, len(set(m["current"]) & set(m["prior"]))))] += 1
        for a, b in combinations(sorted(m["current"]), 2):
            counts["pair/" + a + "/" + b] += 1
    require(n >= 500)
    return dict(
        n=n,
        metrics={
            k: round(v / n, 5) for k, v in sorted(counts.items()) if min(v, n - v) >= 11
        },
    )


def compare(sim, approved):
    require(approved["n"] >= 500)
    a, b = sim["metrics"], approved["metrics"]
    rows = []
    for group in [
        "stratum",
        "visits",
        "months",
        "current",
        "history",
        "overlap",
        "pair",
    ]:
        keys = [k for k in a.keys() & b.keys() if k.startswith(group + "/")]
        if not keys:
            rows.append(dict(group=group, comparable=False))
            continue
        diffs = [abs(a[k] - b[k]) for k in keys]
        rows.append(
            dict(
                group=group,
                comparable=True,
                matched=len(keys),
                max_percentage_points=round(max(diffs) * 100, 3),
                mean_percentage_points=round(sum(diffs) * 100 / len(keys), 3),
            )
        )
    return dict(
        comparisons=rows,
        unmatched=len(a.keys() ^ b.keys()),
        clinical_equivalence="Unestablished",
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("rows", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--approved-profile", type=Path)
    args = p.parse_args()
    result = profile(read(args.rows))
    if args.approved_profile:
        result = compare(result, json.loads(args.approved_profile.read_bytes()))
    emit(args.output, result)
