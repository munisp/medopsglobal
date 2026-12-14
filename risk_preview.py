"""Offline selection for independent risk review and a fictional executive walkthrough."""

from cms_v28 import digest
from common import require
import json, datetime as dt
from pathlib import Path
from health_ops import study
from population import token
import payer_study


def select(cohort, baseline, target, size, seed):
    """Randomized ordering on frozen aliases. Do not select by predicted gain."""
    token(target)
    token(seed)
    members = cohort["members"]
    keys = {token(x["key"]) for x in members}
    require(len(keys) == len(members) == len(baseline) and keys == set(baseline))
    require(all(target in x["prior"] for x in members))
    require(all(x in ("Flag", "Clear") for x in baseline.values()))
    require(type(size) == int and 300 <= size <= min(1000, len(keys)))
    chosen = sorted(members, key=lambda x: digest([seed, x["key"]]))[:size]
    chosen_baseline = {x["key"]: baseline[x["key"]] for x in chosen}
    out = dict(cohort, members=chosen)
    payer_study.freeze(
        dict(cohort=out, target=target, product="Risk", protocol="preflight"),
        "demo-sponsor",
        dt.date.today(),
        "training",
        True,
    )
    manifest = dict(
        frame=digest(sorted(members, key=lambda x: x["key"])),
        seed=digest(seed),
        baseline=digest(chosen_baseline),
        cohort=digest(out),
        target=target,
        eligible=len(keys),
        selected=size,
        production_approved=False,
    )
    return dict(cohort=out, baseline=chosen_baseline, manifest=manifest)


def example(n=300):
    cases = []
    for i in range(n):
        truth = i % 2 == 0

        def label(swap):
            return "Flag" if truth != swap else "Clear"

        cases.append(
            dict(
                id="S" + str(i),
                incumbent=label(i % 11 == 0),
                assisted=label(i % 17 == 0),
                first=label(False),
                second=label(i % 19 == 0),
                adjudicated=label(False),
            )
        )
    return dict(
        rows=cases,
        reviewers=["Reader1", "Reader2", "Referee"],
        baseline_minutes=15 * n,
        assisted_minutes=12 * n,
    )


def preview(p):
    require(set(p) == {"cases", "minutes", "assisted", "rate", "fee"})
    for k, low, high in (
        ("cases", 300, 1000),
        ("minutes", 1, 240),
        ("assisted", 1, 240),
        ("rate", 1, 1000),
        ("fee", 0, 1000000),
    ):
        require(type(p[k]) == int and low <= p[k] <= high)
    sample = example(p["cases"])
    sample.update(
        baseline_minutes=p["cases"] * p["minutes"],
        assisted_minutes=p["cases"] * p["assisted"],
    )
    result = study(sample)
    corrected = introduced = both = 0
    for x in sample["rows"]:
        a = x["incumbent"] != x["first"]
        b = x["assisted"] != x["first"]
        corrected += a and not b
        introduced += b and not a
        both += a and b
    return dict(
        synthetic=True,
        production_approved=False,
        inputs=p,
        corrected=corrected,
        introduced=introduced,
        both_wrong=both,
        comparison=result,
        net_labor_cents=round(result["minutes_difference"] * p["rate"] * 100 / 60)
        - p["fee"] * 100,
        notice="Fictional labels and time assumptions. No customer performance, approval or revenue estimate.",
        next_steps=[
            "Name an independent clinical lead and two readers plus an adjudicator.",
            "Freeze one prior category, sampling frame and baseline before reviewing results.",
            "Use the plan-side sampler after approvals. Submit signed origin, roster and authorization via the IQ study workflow.",
            "Include both missed and unsupported findings. Stop on unresolved exceptions.",
        ],
    )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    p = cli.parse_args()
    result = select(**json.loads(p.source.read_bytes()))
    p.output.mkdir(mode=0o700)
    for k, v in result.items():
        (p.output / (k + ".json")).write_text(json.dumps(v, allow_nan=False))
