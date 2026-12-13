"""Seeded fictional population and offline reference builder. No CMS data or coding mappings."""

import json, random, os, argparse
from pathlib import Path
from functools import lru_cache
from common import require
from cms_v28 import digest
from population import MODELS
from pop_engine import fit, calibrate, evaluate, analyze

CODES = ["SIM" + str(i) for i in range(1, 9)]


def sample(n, seed, year=2026):
    rng = random.Random(seed)
    for i in range(n):
        key = f"S{seed}-{i:06}"
        age = rng.randrange(3)
        network = rng.randrange(3)
        provider = network * 3 + rng.randrange(3)
        coder = rng.randrange(4)
        burden = rng.random() + age * 0.16 + 0.1 * network
        months = rng.choice([6, 9, 12, 12, 12])
        visits = int(months / 12 * max(0, rng.gauss(2 + burden * 4, 3)))
        history = []
        truth = set()
        for y in range(year - 3, year + 1):
            for j, k in enumerate(CODES):
                chance = (
                    0.025
                    + 0.055 * burden
                    + 0.045 * (j % 3)
                    + 0.25 * (j % 2 == 1 and CODES[j - 1] in truth)
                )
                if rng.random() < (0.81 if k in truth else chance):
                    truth.add(k)
                else:
                    truth.discard(k)
            captured = {
                k
                for k in sorted(truth)
                if rng.random()
                < min(
                    0.94, 0.24 + 0.065 * visits + 0.065 * (provider % 3) + 0.035 * coder
                )
            }
            if y == year:
                if rng.random() < (0.06 if coder < 3 else 0.21):
                    captured.add(rng.choice(CODES))
                break
            history.append(
                dict(
                    year=y,
                    categories=sorted(captured),
                    raf=round(3400 + age * 520 + len(captured) * 1490),
                )
            )
        signals = []
        for k in CODES:
            for src in ("Rx", "Lab", "Procedure", "Chart", "Encounter"):
                if rng.random() < (0.31 if k in truth else 0.026):
                    signals.append(
                        dict(
                            source=src,
                            target=k,
                            direction="support",
                            ref=f"EV{len(signals)}",
                            day=f"{year}-{rng.randint(1,months):02}-10",
                        )
                    )
            if k in captured and rng.random() < (0.03 if k in truth else 0.68):
                signals.append(
                    dict(
                        source="Chart",
                        target=k,
                        direction="conflict",
                        ref=f"EV{len(signals)}",
                        day=f"{year}-01-19",
                    )
                )
        context = dict(
            stratum=["65-74", "75-84", "85plus"][age],
            network=f"N{network}",
            coder=f"C{coder}",
            visits=visits,
            months=months,
            signals=signals,
            history=history,
            cost=rng.choice([2500, 3600, 4500, 6000]),
        )
        member = dict(
            key=key,
            provider=f"P{provider}",
            seen=visits > 0,
            prior=history[-1]["categories"],
            current=sorted(captured),
            measures={"SIM-Q": "Met" if visits >= 3 else "Gap"},
            raf={
                k: 3400 + age * 520 + len(captured) * (1490 - 50 * j)
                for j, k in enumerate(MODELS)
            },
            opportunity={k: 0 for k in MODELS},
            engagements=int(visits > 0),
            contacts=1,
            event_count=min(1, visits),
            observations=visits,
        )
        yield dict(id=key, member=member, context=context, validated=sorted(truth))


def build(train, cal, test, codes, year):
    seen = set()

    def unique(rows):
        for r in rows:
            require(
                r["id"] not in seen and r["id"] == r["member"]["key"],
                "Duplicate or overlapping member",
            )
            seen.add(r["id"])
            yield r

    model = fit(unique(train), codes, year)
    calibrate(model, unique(cal))
    return model, evaluate(model, unique(test))


def make_plan(rows, year):
    return dict(
        plan="SIM-Plan",
        period=str(year),
        segment="Medicare Advantage",
        benchmark=7500,
        benchmark_source="SIM-Only",
        versions="SIM-v1",
        members=[r["member"] for r in rows],
    )


def bundle(
    plan, context, model, validation, synthetic, source, budget=20, threshold=0.35
):
    return dict(
        cohort=digest(plan),
        context=context,
        model=model,
        validation=validation,
        synthetic=synthetic,
        source=source,
        budget=budget,
        threshold=threshold,
    )


@lru_cache(1)
def demo():
    year = 2026
    model, validation = build(
        sample(3000, 11), sample(600, 12), sample(600, 13), CODES, year
    )
    rows = list(sample(96, 14))
    plan = make_plan(rows, year)
    return plan, bundle(
        plan,
        {r["id"]: r["context"] for r in rows},
        model,
        validation,
        True,
        "SIM-Only",
        12,
    )


def emit(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, allow_nan=False, separators=(",", ":"))


def read(path):
    with path.open() as f:
        for line in f:
            yield json.loads(line)


def generate(folder, n, year, seed):
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    require(n >= 3000 and 2000 <= year <= 2099 and seed >= 0)
    for j, (name, size) in enumerate(
        [
            ("train", n),
            ("calibration", n // 5),
            ("holdout", n // 5),
            ("pilot", min(500, n // 10)),
        ]
    ):
        with (folder / (name + ".jsonl")).open("x") as f:
            for r in sample(size, seed + j, year):
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
    model, validation = build(
        *(read(folder / (k + ".jsonl")) for k in ("train", "calibration", "holdout")),
        CODES,
        year,
    )
    rows = list(read(folder / "pilot.jsonl"))
    plan = make_plan(rows, year)
    bundle_data = bundle(
        plan,
        {r["id"]: r["context"] for r in rows},
        model,
        validation,
        True,
        "SIM-Only",
        50,
    )
    emit(folder / "cohort.json", plan)
    emit(folder / "packet.json", bundle_data)
    analysis = analyze(plan, bundle_data)
    truth = {r["id"]: r["validated"] for r in rows}
    outcomes = {
        k: [
            (q["target"] in truth[q["member"]]) == (k == "Discovery")
            for q in analysis["queue"]
            if q["kind"] == k
        ]
        for k in ("Discovery", "Integrity")
    }
    report = dict(
        synthetic=True,
        seed=seed,
        year=year,
        train=n,
        calibration=n // 5,
        holdout=n // 5,
        pilot=len(rows),
        validation=validation,
        graph_edges=len(analysis["graph"]),
        review_yield={k: dict(correct=sum(v), n=len(v)) for k, v in outcomes.items()},
        metrics={
            k: analysis[k]
            for k in (
                "prior",
                "observed",
                "expected",
                "recaptured",
                "population_progress",
                "recapture_rate",
                "retrievals",
                "cost",
            )
        },
        hash=digest(bundle_data),
    )
    emit(folder / "validation.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--train", type=int, default=10000)
    p.add_argument("--year", type=int, default=2026)
    p.add_argument("--seed", type=int, default=431)
    a = p.parse_args()
    generate(a.folder, a.train, a.year, a.seed)
