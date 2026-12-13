"""Autonomous, bounded analytics. Outputs create review work, never clinical or financial writes."""

import iq_outcomes
import datetime as dt, math
from collections import Counter, defaultdict
from statistics import median
from common import require
from cms_v28 import digest
import analytic_lab as lab, decision_support as advisor, recovery_models, pop_review


def inputs(s, day, tenant, products, live):
    state = {
        "items": s.get("items", []),
        "plans": [],
        "held": 0,
        "charts": [],
        "day": day,
        "tenant": tenant,
        "products": products,
    }
    if "Risk" in products:
        for p in s.get("populations", []):
            if not p.get("reviewer"):
                continue
            try:
                pop_review.check(s, p, tenant, day, live)
                state["plans"].append(p)
            except ValueError:
                state["held"] += 1
    if "Integrity" in products:
        state["charts"] = s.get("charts", [])
    return state


def finding(summary, action, metrics, flag=False, available=True):
    return dict(
        summary=summary,
        action=action,
        metrics=metrics,
        status="Unavailable" if not available else "Review" if flag else "Monitor",
    )


def data_quality(c):
    checks = Counter()
    seen = set()
    bad = set()
    for r in c["items"]:
        reasons = []
        if r["id"] in seen:
            reasons.append("duplicate")
        seen.add(r["id"])
        if not r.get("opened"):
            reasons.append("missing_opened")
        else:
            try:
                if dt.date.fromisoformat(r["opened"]) > c["day"]:
                    reasons.append("future")
            except (TypeError, ValueError):
                reasons.append("invalid_date")
        if not r.get("owner") or not r.get("payer"):
            reasons.append("missing_assignment")
        if not (0 <= r["paid"] <= r["amount"] and r["amount"] > 0):
            reasons.append("balance")
        if r["paid"] != sum(
            p["cents"] for p in r.get("postings", []) if not p.get("reversed")
        ):
            reasons.append("posting_mismatch")
        if reasons:
            bad.add(r["id"])
            checks.update(reasons)
    c["valid"] = [i for i in c["items"] if i["id"] not in bad]
    c["issues"] = dict(checks)
    return finding(
        f"{len(bad)} claims held from modeling",
        "Reconcile inputs and compare posting totals",
        dict(
            records=len(c["items"]),
            rejected=len(bad),
            checks=dict(checks),
            held_plans=c["held"],
        ),
        bool(bad or c["held"]),
    )


def governance(c):
    plans = [p["pi"]["result"] for p in c["plans"] if p.get("pi")]
    routes = [
        dict(model=p["model"], **p.get("guard", dict(mode="unmonitored")))
        for p in plans
    ]
    model = c["config"].get("federation")
    valid = False
    if model:
        v = model["validation"]
        require(
            model["model"] == lab.VERSION
            and digest(model["weights"]) == model["version"]
            and len(model["weights"]) == 5
            and all(math.isfinite(w) and abs(w) <= 20 for w in model["weights"])
        )
        valid = (
            model["sites"] >= 3
            and v["pairs"] >= 100
            and 0 <= v["brier"] < v["baseline"] <= 1
        )
        # Compare current independently adjudicated outcomes to the approved comparator.
        recent = model.get("monitor")
        if c["live"] and (not recent or model.get("protocol") != "masked-v1"):
            valid = False
        if recent:
            valid = (
                valid
                and recent["pairs"] >= 100
                and 0 <= recent["brier"] < recent["baseline"] <= 1
            )
    c["model"] = model if valid else None
    blocked = any(r["mode"] != "graph" for r in routes) or not valid or c["held"]
    return finding(
        "Review model coverage" if blocked else "Validation checks passed",
        "Check drift, hold failed versions and verify labels",
        dict(
            population=routes,
            comparison=(
                c["config"].get("comparison", []) if "Risk" in c["products"] else []
            ),
            payment_model=model["version"] if valid else "held",
            validation=model["validation"] if model else None,
        ),
        bool(blocked),
    )


def revenue(c):
    valid = c["valid"]
    items = [r for r in valid if r["state"] != "Closed"]
    total = sum(r["amount"] - r["paid"] for r in items)
    curve = lab.survival(valid, c["day"])
    peers = []
    for p in c["config"].get("peers", []):
        group = [r for r in valid if r["specialty"] == p["specialty"]]
        if c["live"] and p.get("organizations", 0) < 3:
            continue
        if p["n"] < 11 or len(group) < 11 and c["live"]:
            continue
        if group and p["billed"] > 0:
            peers.append(
                dict(
                    specialty=p["specialty"],
                    n=len(group),
                    delta_pp=round(
                        100
                        * (
                            sum(x["paid"] for x in group)
                            / sum(x["amount"] for x in group)
                            - p["paid"] / p["billed"]
                        ),
                        2,
                    ),
                )
            )
    urgent = sum(i["flag"] for i in items)
    return finding(
        f"{len(items)} open claims · {urgent} due soon",
        "Review urgent balances and payment timing",
        dict(
            open_cents=total,
            due=urgent,
            survival=curve[:60],
            peer_comparison=peers,
            forecast=recovery_models.assess(valid, c["day"]),
        ),
        urgent > 0,
    )


def denials(c):
    cohorts = defaultdict(lambda: [0, 0])
    for r in c["valid"]:
        age = (c["day"] - dt.date.fromisoformat(r["opened"])).days
        if 0 <= age < 60:
            cohorts[(r["payer"], r["reason"], r["specialty"])][int(age >= 30)] += 1
    rows = [
        dict(payer=k[0], reason=k[1], specialty=k[2], recent=a, prior=b, increase=a - b)
        for k, (a, b) in cohorts.items()
        if a > b
    ]
    rows.sort(key=lambda r: -r["increase"])
    return finding(
        f"{len(rows)} growing payer and reason groups",
        "Verify volume changes before investigating a potential driver",
        dict(drivers=rows[:15], shifts=c["scan"]["shifts"]),
        any(x["increase"] >= 5 for x in rows),
    )


def population(c):
    signals = [
        q
        for p in c["plans"]
        if "pi" in p
        for q in p["pi"]["result"]["queue"]
        if q["kind"] == "Discovery"
    ]
    return finding(
        f"{len(signals)} discovery signals",
        "Validate primary evidence before any clinical decision",
        dict(
            plans=len(c["plans"]),
            discovery=len(signals),
            unseen=sum(not x["prior_years"] for x in signals),
        ),
        bool(signals),
        bool(c["plans"]),
    )


def integrity(c):
    conflicts = sum(
        q["kind"] == "Integrity"
        for p in c["plans"]
        if "pi" in p
        for q in p["pi"]["result"]["queue"]
    )
    graph = defaultdict(list)
    for r in c["valid"]:
        for p in r.get("postings", []):
            if not p.get("reversed") and p.get("ref"):
                graph[digest([r["payer"], p.get("trace") or p["ref"]])].append(r)
    groups = [
        dict(
            claims=sorted({x["name"] for x in rows}),
            owners=len({x["owner"] for x in rows}),
        )
        for rows in graph.values()
        if len({x["id"] for x in rows}) > 1
    ]
    model = c["model"]
    scores = (
        sorted(
            (lab.explain(model["weights"], r) for r in c["valid"]),
            key=lambda r: -r["probability"],
        )[:25]
        if model
        else []
    )
    flags = [x for x in c["scan"]["rows"] if x["flags"]]
    return finding(
        f"{conflicts} contradictions · {len(groups)} shared remittances",
        "Verify allocation and source records. Shared references may be valid.",
        dict(
            conflicts=conflicts,
            related=groups[:25],
            payment_networks=iq_outcomes.networks(c["valid"]),
            prediction=scores,
            anomalies=flags[:15],
        ),
        bool(
            groups or conflicts or flags or any(r["probability"] >= 0.7 for r in scores)
        ),
    )


def evidence(c):
    signals = Counter()
    types = Counter()
    for p in c["plans"]:
        if "pi" not in p:
            continue
        for q in p["pi"]["result"]["queue"]:
            events = q["evidence"]
            types.update(e["source"] for e in events)
            signals["no_primary_pointer"] += int(not events)
            signals["multiple_sources"] += int(len({e["source"] for e in events}) >= 2)
            signals["disagreement"] += int(
                any(e["direction"] == "support" for e in events) and q["conflict"]
            )
    pending = sum(x["state"] != "Verified" for x in c["charts"])
    return finding(
        f"{pending} pending charts",
        "Resolve gaps and conflicting sources in the Risk timeline",
        dict(pending=pending, sources=dict(types), checks=dict(signals)),
        bool(pending or signals["disagreement"] or signals["no_primary_pointer"]),
        bool(c["charts"] or c["plans"]),
    )


def margins(rows, change=0):
    require(type(change) is int and -50 <= change <= 50)
    result = []
    for r in rows:
        n = r["volume"]
        a = r["allowed"]
        cost = r["cost"]
        b = r["collection_bps"]
        require(
            all(type(z) is int and 0 <= z <= 10**9 for z in [n, a, b, cost])
            and b <= 10000
        )
        margin = lambda z: n * a * b * (100 + z) // 1000000 - cost * n
        result.append(
            dict(
                payer=r["payer"], current_cents=margin(0), scenario_cents=margin(change)
            )
        )
    return result


def contracts(c):
    rows = margins(c["config"].get("contracts", []))
    count = sum(x["current_cents"] < 0 for x in rows)
    return finding(
        f"{count} negative payer margins",
        "Model rate changes and confirm cost assumptions",
        dict(margins=rows),
        count > 0,
        bool(rows),
    )


def quality(c):
    gaps = Counter()
    if "Quality" in c["products"]:
        for p in c["plans"]:
            for m in p["members"]:
                gaps.update(k for k, v in m["measures"].items() if v == "Gap")
    return finding(
        f"{sum(gaps.values())} source measure gaps",
        "Verify exclusions and qualifying events",
        dict(gaps=dict(gaps)),
        bool(gaps),
        bool(c["plans"] and "Quality" in c["products"]),
    )


def geo(c):
    raw = c["config"].get("access")
    if not raw or "Risk" not in c["products"]:
        return finding(
            "No approved coverage inputs",
            "Supply aggregate cells and sites",
            {},
            available=False,
        )
    a = lab.access(raw)
    return finding(
        f"{a['unserved']} members outside available capacity",
        "Review distance, site capacity and local accessibility",
        a,
        a["unserved"] > 0,
    )


def workforce(c):
    scan = c["scan"]
    overdue = sum(x["deadline"] < 0 for x in scan["rows"])
    return finding(
        f"{len(scan['moves'])} reassignments suggested",
        "Review staff skills and capacity before reallocating",
        dict(
            before=scan["before"],
            after=scan["after"],
            moves=scan["moves"],
            overdue_in_priority_queue=overdue,
        ),
        bool(scan["moves"] or overdue),
    )


def executive(c):
    flags = [k for k, v in c["reports"].items() if v["status"] == "Review"]
    impact = lab.impact(c["config"]["impact"]) if c["config"].get("impact") else None
    return finding(
        f"{len(flags)} workstreams need attention",
        "Prioritize unresolved data and integrity findings",
        dict(
            review=flags,
            intervention=impact,
            forecast_validation=c["config"].get("calibration"),
        ),
        bool(flags),
    )


AGENTS = {
    "Data quality": data_quality,
    "Model governance": governance,
    "Revenue": revenue,
    "Denials": denials,
    "Population": population,
    "Coding integrity": integrity,
    "Clinical evidence": evidence,
    "Contract intelligence": contracts,
    "Quality": quality,
    "Geospatial": geo,
    "Workforce": workforce,
    "Executive": executive,
}


def run(c, config, live):
    c.update(config=config, live=live, reports={})
    for name, agent in AGENTS.items():
        c["reports"][name] = agent(c)
        if name == "Data quality":
            c["scan"] = advisor.scan(c["valid"], c["day"])
    return c["reports"]
