"""Aggregate reference graph and member-level review signals. Never writes diagnoses."""

import adaptive
from collections import Counter, defaultdict
from math import sqrt, log, exp
import datetime as dt
from common import require
from population import token
from specialties import number, exact
from cms_v28 import digest

VERSION = "pi-1"


def ratio(a, b):
    return round(100 * a / b, 2) if b else None


def validate(x, keys, year):
    exact(x, "stratum network coder visits months signals history cost")
    for k in ("stratum", "network", "coder"):
        token(x[k])
    number(x, "visits", 1000)
    number(x, "cost", 10000000, 1)
    number(x, "months", 12, 1)
    require(isinstance(x["history"], list) and len(x["history"]) <= 8)
    seen = set()
    for h in x["history"]:
        exact(h, "year categories raf")
        require(
            type(h["year"]) == int
            and year - 10 <= h["year"] < year
            and h["year"] not in seen
        )
        seen.add(h["year"])
        require(
            isinstance(h["categories"], list) and all(token(k) for k in h["categories"])
        )
        number(h, "raf", 100000000)
    require(isinstance(x["signals"], list) and len(x["signals"]) <= 100)
    for s in x["signals"]:
        exact(s, "source target direction ref day")
        require(
            s["source"] in ("Rx", "Lab", "Procedure", "Chart", "Encounter")
            and s["direction"] in ("support", "conflict")
            and token(s["ref"])
            and s["target"] in keys
            and dt.date.fromisoformat(s["day"]).year == year
        )


def fit(rows, codes, year):
    """Accumulate per-stratum prevalence and sparse typed directional associations."""
    require(
        1 <= len(codes) <= 256
        and len(set(codes)) == len(codes)
        and all(token(k) for k in codes)
    )
    counts = defaultdict(Counter)
    links = defaultdict(Counter)
    seen = set()
    for r in rows:
        key = token(r["id"])
        require(key not in seen)
        seen.add(key)
        x = r["context"]
        validate(x, codes, year)
        truth = set(r["validated"])
        require(truth <= set(codes))
        row = counts[x["stratum"]]
        row["#"] += 1
        row.update(truth)
        for src in {"HCC." + i for i in truth} | {
            s["source"] + "." + s["target"]
            for s in x["signals"]
            if s["direction"] == "support"
        }:
            links[src]["#"] += 1
            links[src].update(truth)
    require(len(seen) >= 500 and min(c["#"] for c in counts.values()) >= 50)
    rates = {g: {k: [v[k], v["#"]] for k in codes} for g, v in counts.items()}
    edges = {}
    for src, c in sorted(links.items()):
        for k in codes:
            if src == "HCC." + k or min(c[k], c["#"] - c[k]) < 11:
                continue
            edges.setdefault(src, {})[k] = [c[k], c["#"]]
    overall = {k: sum(c[k] for c in counts.values()) / len(seen) for k in codes}
    return dict(
        version=VERSION,
        year=year,
        n=len(seen),
        codes=codes,
        rates=rates,
        edges=edges,
        overall=overall,
    )


def likelihood(m, x, model, k):
    a, n = model["rates"][x["stratum"]][k]
    base = (a + 1) / (n + 2)
    links = []
    for key in sorted(
        {"HCC." + i for i in m["current"] if i != k}
        | {
            s["source"] + "." + s["target"]
            for s in x["signals"]
            if s["direction"] == "support"
        }
    ):
        pair = model["edges"].get(key, {}).get(k)
        if pair:
            yes, total = pair
            p = (yes + 1) / (total + 2)
            b = model["overall"][k]
            lift = p / b
            if lift > 1.1:
                links.append(
                    dict(
                        node=key,
                        lift=round(lift, 2),
                        support=total,
                        conditional=round(p, 4),
                    )
                )
    links.sort(key=lambda z: -z["lift"])
    evidence = [s for s in x["signals"] if s["target"] == k]
    conflict = any(s["direction"] == "conflict" for s in evidence)
    score = (
        log(base / (1 - base)) + sum(log(l["lift"]) for l in links[:3]) - 2 * conflict
    )
    return 1 / (1 + exp(-score)), links[:3], evidence, conflict


def estimate(row, model):
    m, x = row["member"], row["context"]
    for k in model["codes"]:
        if k in m["prior"] or k in m["current"]:
            continue
        prob, *_ = likelihood(m, x, model, k)
        yield k, int(prob * 10), int(k in row["validated"])


def calibrate(model, calibration):
    bins = defaultdict(Counter)
    prior = defaultdict(Counter)
    claims = defaultdict(Counter)
    observations = signals = 0
    for r in calibration:
        observations += 1
        signals += adaptive.supports(r["context"])
        for k, b, y in estimate(r, model):
            bins[str(b)][y] += 1
            prior[k][y] += 1
            claims[adaptive.bucket(r["context"], k)][y] += 1
    require(observations > 0)
    model["support_density"] = round(signals / observations, 5)
    model["claims"] = {
        i: [c[1], c.total()]
        for i, c in claims.items()
        if c.total() >= 40 and min(c[0], c[1]) >= 11
    }
    model["baseline"] = {k: (v[1] + 1) / (v.total() + 2) for k, v in prior.items()}
    model["calibration"] = {
        i: [c[1], c.total()] for i, c in bins.items() if c.total() >= 50
    }
    require(
        model["calibration"] and set(prior) == set(model["codes"]),
        "Incomplete calibration coverage",
    )
    return model


def evaluate(model, rows):
    n = events = 0
    err = baseline = 0
    bins = defaultdict(Counter)
    selected = []
    alt = ref = count = 0
    for r in rows:
        for k, b, y in estimate(r, model):
            other = adaptive.fallback(model, r["context"], k)
            if other is not None:
                count += 1
                alt += (other - y) ** 2
                ref += (model["baseline"][k] - y) ** 2
            if str(b) not in model["calibration"]:
                continue
            a, d = model["calibration"][str(b)]
            p = (a + 1) / (d + 2)
            n += 1
            events += y
            err += (p - y) ** 2
            baseline += (model["baseline"][k] - y) ** 2
            bins[str(b)][y] += 1
            selected.append((p, y))
    require(n >= 100)
    selected.sort(key=lambda z: -z[0])
    top = selected[: max(1, n // 10)]
    return dict(
        pairs=n,
        claims_only=dict(
            pairs=count,
            brier=round(alt / count, 5) if count else None,
            baseline_brier=round(ref / count, 5) if count else None,
        ),
        brier=round(err / n, 5),
        baseline_brier=round(baseline / n, 5),
        prevalence=ratio(events, n),
        top_decile_precision=ratio(sum(y for _, y in top), len(top)),
        calibration=[
            dict(
                bin=i,
                observed=ratio(c[1], c.total()),
                n=c.total(),
                predicted=ratio(
                    model["calibration"][i][0] + 1, model["calibration"][i][1] + 2
                ),
            )
            for i, c in sorted(bins.items())
        ],
    )


def analyze(plan, packet):
    model, context = packet["model"], packet["context"]
    keys = model["codes"]
    year = int(plan.get("service_year", plan["period"]))
    rows = plan["members"]
    require(
        model["version"] == VERSION
        and model["year"] == year
        and 1 <= len(keys) <= 256
        and len(set(keys)) == len(keys)
        and model["n"] >= 500
    )
    require(set(context) == {m["key"] for m in rows})
    require(
        len(keys) * len(rows) <= 100000, "Partition the cohort for interactive review"
    )
    require(1 <= packet["budget"] <= len(rows) and type(packet["budget"]) == int)
    for k in keys:
        token(k)
        require(0 < model["overall"][k] < 1)
    for a, n in model["calibration"].values():
        require(0 <= a <= n and n >= 50)
    validation = packet["validation"]
    require(
        validation["pairs"] >= 100
        and 0 <= validation["brier"] <= 1
        and 0 <= validation["baseline_brier"] <= 1
        and 0 <= validation["top_decile_precision"] <= 100
    )
    require(
        isinstance(validation["calibration"], list)
        and len(validation["calibration"]) <= 10
    )
    for v in validation["calibration"]:
        require(
            token(v["bin"])
            and v["n"] > 0
            and 0 <= v["observed"] <= 100
            and 0 <= v["predicted"] <= 100
        )
    for src, edges in model["edges"].items():
        require(isinstance(src, str) and set(edges) <= set(keys))
        for a, n in edges.values():
            require(11 <= a <= n - 11 and n <= model["n"])
    guard = adaptive.monitor(model, validation, context)
    if guard["mode"] == "unmonitored" and not packet["synthetic"]:
        guard["mode"] = "hold"
    cost = Counter()
    groups = defaultdict(Counter)
    totals = defaultdict(Counter)
    queue = []
    timelines = {}
    for m in rows:
        key = m["key"]
        x = context[key]
        validate(x, keys, year)
        require(
            x["stratum"] in model["rates"]
            and set(m["current"] + m["prior"]) <= set(keys),
            "Unmatched population or category version",
        )
        timelines[key] = dict(
            history=sorted(x["history"], key=lambda h: h["year"]),
            current=m["current"],
            prior=m["prior"],
            signals=x["signals"],
            raf=m["raf"],
            visits=x["visits"],
            months=x["months"],
            cost=x["cost"],
        )
        cost[key] = x["cost"]
        observed = expected = 0
        for k in keys:
            a, n = model["rates"][x["stratum"]][k]
            require(11 <= a <= n - 11 and n >= 50, "Reference cell too small")
            p = a / n
            v = totals[k]
            v["expected"] += p
            v["observed"] += int(k in m["current"])
            v["prior"] += int(k in m["prior"])
            v["recaptured"] += int(k in m["prior"] and k in m["current"])
            expected += p
            observed += int(k in m["current"])
            raw, links, evidence, conflict = likelihood(m, x, model, k)
            if k in m["current"]:
                if not conflict:
                    continue
                kind = "Integrity"
                probability = None
            else:
                if k in m["prior"] or guard["mode"] == "hold":
                    continue
                cell = model["calibration"].get(str(int(raw * 10)))
                if guard["mode"] == "claims":
                    probability = adaptive.fallback(model, x, k)
                    if probability is None:
                        continue
                    probability = round(probability, 4)
                    links = []
                else:
                    if not cell or not links:
                        continue
                    probability = round((cell[0] + 1) / (cell[1] + 2), 4)
                if probability < packet["threshold"]:
                    continue
                kind = "Discovery"
            queue.append(
                dict(
                    member=key,
                    target=k,
                    kind=kind,
                    route=guard["mode"] if kind == "Discovery" else "conflict",
                    probability=probability,
                    prior_years=[
                        h["year"] for h in x["history"] if k in h["categories"]
                    ],
                    links=links,
                    evidence=evidence,
                    conflict=conflict,
                    cost=x["cost"],
                )
            )
        for factor, g in [
            ("Provider", m["provider"]),
            ("Network", x["network"]),
            ("Coder", x["coder"]),
            (
                "Observation",
                (
                    "<2"
                    if 12 * x["visits"] / x["months"] < 2
                    else "2–5" if 12 * x["visits"] / x["months"] < 6 else "6+"
                ),
            ),
        ]:
            v = groups[factor, g]
            v["n"] += 1
            v["observed"] += observed
            v["expected"] += expected
    # Stratified expected counts. Reference estimation error is shared within strata.
    strata = Counter(x["stratum"] for x in context.values())
    prevalence = []
    for k, v in totals.items():
        variance = 0
        for g, size in strata.items():
            a, n = model["rates"][g][k]
            p = a / n
            variance += size * p * (1 - p) * (1 + size / n)
        margin = 1.96 * sqrt(variance)
        e = v["expected"]
        prevalence.append(
            dict(
                category=k,
                expected=round(e, 2),
                observed=v["observed"],
                low=round(max(0, e - margin), 1),
                high=round(min(len(rows), e + margin), 1),
                direction=(
                    "Below"
                    if v["observed"] < e - margin
                    else "Above" if v["observed"] > e + margin else "Within"
                ),
            )
        )
    variations = [
        dict(
            factor=f,
            group=g,
            n=v["n"],
            observed=v["observed"],
            expected=round(v["expected"], 1),
            ratio=ratio(v["observed"], v["expected"]),
        )
        for (f, g), v in sorted(groups.items())
        if v["n"] >= 11
    ]
    sums = sum(totals.values(), Counter())
    e = sums["expected"]
    # One retrieval per member. Conflict reviews first, then estimated yield per dollar.
    queue.sort(
        key=lambda x: (
            x["kind"] != "Integrity",
            -(x["probability"] or 0) / x["cost"],
            x["member"],
            x["target"],
        )
    )
    chosen = adaptive.selection(queue, packet["budget"], packet.get("policy"))
    selected = [q for q in queue if q["member"] in chosen]
    return dict(
        reference=packet["source"],
        guard=guard,
        policy=packet.get("policy"),
        synthetic=packet["synthetic"],
        model=digest(model),
        validation=packet["validation"],
        reference_size=model["n"],
        expected=round(e, 2),
        observed=sums["observed"],
        prior=sums["prior"],
        recaptured=sums["recaptured"],
        recapture_rate=ratio(sums["recaptured"], sums["prior"]),
        population_progress=ratio(sums["recaptured"], e),
        observed_ratio=ratio(sums["observed"], e),
        prevalence=prevalence,
        variation=variations,
        queue=selected,
        eligible=len(queue),
        retrievals=len(chosen),
        cost=sum(cost[m] for m in chosen),
        timelines=timelines,
        graph=[
            dict(source=src, target=k, positive=a, n=n)
            for src, edges in model["edges"].items()
            for k, (a, n) in edges.items()
        ],
    )


def sensitivity(rows, blend, stress):
    require(0 <= blend <= 100 and -20 <= stress <= 20)
    mean = lambda k: sum(m["raf"][k] for m in rows) / len(rows) / 10000
    estimate = (mean("V28") * blend + mean("V24") * (100 - blend)) / 100
    return dict(
        blend=blend,
        stress=stress,
        base=round(estimate, 5),
        scenario=round(estimate * (1 + stress / 100), 5),
    )
