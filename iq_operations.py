"""Review-only IQ integrations. No outbound submissions or changes to source records."""

import os, json, math, datetime as dt
from collections import defaultdict, Counter
from common import require, find, text
from cms_v28 import digest
from iq_bridge import signed, verify, active
from iq_validation import eligible, features, predict

ACTIONS = {"iq_model", "iq_reference"}


def qualified_model(approval, r):
    if "qualification" in approval:
        require(
            approval["qualification"]["model"]
            == digest(dict(library=r["library"], weights=r["weights"])),
            "Clinical validation applies to another model",
        )


def current(s, product, tenant, t):
    record = s.get("product_evidence", {}).get(product)
    require(
        record and verify(record["packet"], tenant, t)["product"] == product,
        "Current " + product + " approval required",
    )


def guard(s, cid, tenant, t):
    if any(c["case"] == cid for c in s.get("charts", [])):
        current(s, "Integrity", tenant, t)
        current(s, "Revenue", tenant, t)
        approval = verify(s["product_evidence"]["Integrity"]["packet"], tenant, t)
        if "qualification" in approval:
            libs = {
                lib["version"]: library_hash(lib)
                for lib in s.get("libraries", [])
                if lib.get("reviewer")
            }
            require(
                all(
                    libs.get(c["version"]) == approval["qualification"]["library"]
                    for c in s["charts"]
                    if c["case"] == cid
                ),
                "Chart library is outside the approved release",
            )


def payload(envelope, tenant, t, kind):
    r = signed(envelope)
    require(
        r["tenant"] == tenant
        and r["kind"] == kind
        and r["image"] == os.environ.get("IMAGE")
        and r["image"]
    )
    start, end = map(dt.date.fromisoformat, (r["issued"], r["expires"]))
    require(start <= t < end <= start + dt.timedelta(days=90), "Expired IQ input")
    return r


def apply(s, op, p, actor, tenant, t):
    packet = json.loads(text(p, "packet", 900000))
    r = payload(packet, tenant, t, op)
    record = dict(
        packet=packet, actor=actor, reference=text(p, "ticket"), issued=r["issued"]
    )
    if op == "iq_model":
        current(s, "Integrity", tenant, t)
        weights = r["weights"]
        require(
            isinstance(weights, dict)
            and 0 < len(weights) <= 30000
            and all(
                type(v) in (int, float) and math.isfinite(v) and abs(v) <= 100
                for v in weights.values()
            )
        )
        require(
            any(
                lib.get("reviewer") and library_hash(lib) == r["library"]
                for lib in s.get("libraries", [])
            ),
            "Approve matching terminology first",
        )
        # Tie the model to its validation artifact and deployment.
        require(
            r["validation"]
            == verify(s["product_evidence"]["Integrity"]["packet"], tenant, t)[
                "evidence"
            ]["nlp_validation"]
        )
        qualified_model(
            verify(s["product_evidence"]["Integrity"]["packet"], tenant, t), r
        )
        target, key = s, "iq_model"
    else:
        plan = find(s["populations"], p)
        require(plan.get("reviewer") and r["cohort"] == plan["fingerprint"])
        current(s, "Quality", tenant, t)
        require(
            r["rights"]
            == verify(s["product_evidence"]["Quality"]["packet"], tenant, t)[
                "evidence"
            ]["benchmark_rights"]
        )
        require(
            text(r, "source")
            and text(r, "population")
            and r["segment"] == plan["segment"]
            and r["period"] == plan["period"]
        )
        approval = verify(s["product_evidence"]["Quality"]["packet"], tenant, t)
        if "qualification" in approval:
            require(approval["qualification"]["versions"] == digest(plan["versions"]))
        measures = {k for m in plan["members"] for k in m["measures"]}
        require(
            isinstance(r["rates"], dict) and set(r["rates"]) == measures and measures
        )
        for row in r["rates"].values():
            require(
                type(row["met"]) is int
                and type(row["eligible"]) is int
                and 0 <= row["met"] <= row["eligible"]
                and row["eligible"] >= 30
            )
        target, key = plan, "iq_reference"
    old = target.get(key)
    require(
        not old
        or dt.date.fromisoformat(r["issued"]) > dt.date.fromisoformat(old["issued"]),
        "Newer signed version required",
    )
    target[key] = record


def library_hash(lib):
    return digest({k: lib[k] for k in ("source", "terms", "version")})


def model(s, tenant, t):
    if not s.get("iq_model"):
        return None
    try:
        r = payload(s["iq_model"]["packet"], tenant, t, "iq_model")
        approval = verify(s["product_evidence"]["Integrity"]["packet"], tenant, t)
        qualified_model(approval, r)
        require(r["validation"] == approval["evidence"]["nlp_validation"])
        lib = next(x for x in reversed(s["libraries"]) if x.get("reviewer"))
        require(r["library"] == library_hash(lib))
        return r
    except (KeyError, ValueError, StopIteration, TypeError):
        return None


def shadow(s, chart, raw, tenant, t):
    r = model(s, tenant, t)
    if not r:
        return
    pages = raw.split("\f")
    scores = [
        (
            round(predict(r["weights"], features(span, pages)), 5)
            if eligible(span)
            else None
        )
        for span in chart["spans"]
    ]
    chart["shadow"] = dict(model=digest(r), scores=scores)


def metrics(s, tenant, t):
    r = model(s, tenant, t)
    groups = defaultdict(Counter)
    for c in s.get("charts", []):
        if not active(c) or "shadow" not in c:
            continue
        g = groups[c["shadow"]["model"]]
        for score, label in zip(c["shadow"]["scores"], c["decisions"]):
            if score is None or label not in ("Supported", "Unsupported"):
                continue
            y = int(label == "Supported")
            g["reviewed"] += 1
            g["positive"] += y
            g["predicted"] += int(score >= 0.5)
            g["true_positive"] += int(score >= 0.5) * y
            g["error"] += (score - y) ** 2

    def ratio(a, b):
        return round(a / b, 4) if b else None

    return dict(
        state="Shadow" if r else "Suspended" if s.get("iq_model") else "No model",
        version=digest(r) if r else None,
        groups=[
            dict(
                version=k,
                reviewed=g["reviewed"],
                precision=ratio(g["true_positive"], g["predicted"]),
                candidate_recall=ratio(g["true_positive"], g["positive"]),
                brier=ratio(g["error"], g["reviewed"]),
            )
            for k, g in groups.items()
        ],
    )


def benchmarks(s, reports, tenant, t):
    for plan, report in zip(s.get("populations", []), reports):
        if not plan.get("iq_reference"):
            continue
        try:
            r = payload(plan["iq_reference"]["packet"], tenant, t, "iq_reference")
            approval = verify(s["product_evidence"]["Quality"]["packet"], tenant, t)
            if "qualification" in approval:
                require(
                    approval["qualification"]["versions"] == digest(plan["versions"])
                )
            require(
                r["rights"] == approval["evidence"]["benchmark_rights"]
                and r["cohort"] == plan["fingerprint"]
            )
        except (KeyError, ValueError, TypeError):
            report["reference_status"] = "Suspended"
            continue
        report["reference_status"] = (
            r["source"] + " · " + r["population"] + " · expires " + r["expires"]
        )
        for q in report["quality"]:
            b = r["rates"][q["measure"]]
            q["peer_bps"] = 10000 * b["met"] // b["eligible"]
            q["peer_n"] = b["eligible"]
            q["delta_bps"] = q["bps"] - q["peer_bps"] if q["bps"] is not None else None
            q["review"] = q["eligible"] >= 10 and q["delta_bps"] < -1000
        report["kpi"]["Provider flags"] = sum(q["review"] for q in report["quality"])


def followup(s, links, reports):
    plans = {p["id"]: p for p in s.get("populations", [])}
    by_id = {r["id"]: r for r in reports}
    members = {
        p["id"]: {m["key"]: m for m in p["members"]}
        for p in plans.values()
        if p.get("reviewer")
    }
    cases = defaultdict(list)
    queue = {(r["id"], m["member"]): m for r in reports for m in r.get("queue", [])}
    for link in links:
        p = plans[link["plan"]]
        key = link["member"]
        target = link["target"]
        outcome = "Awaiting later cohort"
        if link["state"] == "Accept evidence":
            for later in sorted(plans.values(), key=lambda x: x["period"]):
                if not (
                    later.get("reviewer")
                    and later["plan"] == p["plan"]
                    and later["segment"] == p["segment"]
                    and later["versions"] == p["versions"]
                    and all(
                        len(a) == 4 and a.isdigit()
                        for a in (p["period"], later["period"])
                    )
                    and later["period"] > p["period"]
                ):
                    continue
                m = members[later["id"]].get(key)
                if not m or m["provider"] != members[p["id"]][key]["provider"]:
                    continue
                if link["product"] == "Quality":
                    outcome = m["measures"].get(target, "Unreported")
                else:
                    outcome = "Recorded" if target in m["current"] else "Absent"
                link["observed_period"] = later["period"]
                break
        else:
            outcome = link["state"]
        link["outcome"] = outcome
        item = dict(
            product=link["product"], target=target, state=link["state"], outcome=outcome
        )
        cases[link["chart"]].append(item)
        if (p["id"], key) in queue:
            queue[p["id"], key].setdefault("evidence", []).append(item)
        counts = by_id[p["id"]].setdefault("evidence_counts", {})
        counts[outcome] = counts.get(outcome, 0) + 1
    return cases
