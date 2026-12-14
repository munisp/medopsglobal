"""Frozen payer cohorts, independent blinded chart abstraction and evidence review."""

from collections import Counter
import datetime as dt
import json, math, os, re
import population, iq_bridge, iq_qualification, payer_origin
from cms_v28 import digest
import payer_exchange, payer_program
from common import require

LABELS = {"Quality": ["Gap", "Met", "Excluded"], "Risk": ["Flag", "Clear"]}
ROLES = {
    "open": "sponsor",
    "milestone": "compliance",
    "receipt": "compliance",
    "provider": "director",
    "confirm_provider": "director",
    "approve": "director",
    "resolve": "adjudicator",
    "accept": "director",
    "evidence": "compliance",
    "stop": "director",
}
READERS = ("reader1", "reader2")
THRESHOLDS = dict(
    minimum=300, per_class=50, precision=9000, recall=9000, agreement=9000
)


def freeze(p, actor, t, tenant, demo):
    cohort = p["cohort"]
    space = {}
    population.apply(
        space, "plan_load", dict(packet=json.dumps(cohort)), actor, True, t
    )
    product = p["product"]
    target = population.token(p["target"])
    require(product in LABELS and re.fullmatch("[0-9]{4}", cohort["period"]))
    values = {}
    for m in cohort["members"]:
        if product == "Quality":
            values[m["key"]] = m["measures"][target]
        else:
            require(
                target in m["prior"], "Risk cohort requires prior category in every row"
            )
            values[m["key"]] = "Clear" if target in m["current"] else "Flag"
    require(len(set(values.values())) >= 2, "Include positive and negative examples")
    if demo:
        roster = payer_origin.roster(
            tenant, {k: "demo-" + k for k in payer_origin.ROLES}
        )
        synthetic = True
        source = "training"
    else:
        evidence = payer_origin.origin(p["provenance"], cohort, tenant, t)
        synthetic = evidence["classification"] == "synthetic"
        roster = payer_origin.roster(tenant, p["roster"])
        source = digest(evidence)
    scope = dict(
        tenant=tenant,
        product=product,
        target=target,
        protocol=population.token(p["protocol"]),
        plan=cohort["plan"],
        year=cohort["period"],
        segment=cohort["segment"],
        version=cohort["versions"],
        cohort=digest(cohort),
        predictions=digest(values),
        thresholds=THRESHOLDS,
        synthetic=synthetic,
        roster=roster,
        source=source,
        image=os.getenv("IMAGE", "local"),
        study_version=2,
    )
    if not synthetic and "baseline" in evidence:
        require(re.fullmatch("[a-f0-9]{64}", evidence["baseline"]))
        scope["baseline"] = evidence["baseline"]
    values = dict(
        sorted(values.items(), key=lambda item: digest([scope["cohort"], item[0]]))
    )
    return dict(
        scope=scope,
        id=digest(scope),
        values=values,
        assigned={"sponsor": actor},
        reviews={},
        resolutions={},
        audit=[],
        phase="Protocol",
        opened=str(t),
    )


def lower(hits, n):
    if not n:
        return 0
    z = 1.959963984540054
    p = hits / n
    return math.floor(
        10000
        * (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)))
        / (1 + z * z / n)
    )


def metrics(s):
    labels = LABELS[s["scope"]["product"]]
    cells = Counter()
    agree = 0
    unresolved = 0
    for key, prediction in s["values"].items():
        a, b = [s["reviews"][key][role]["label"] for role in READERS]
        agree += int(a == b)
        truth = a if a == b else s["resolutions"][key]["label"]
        if truth == "Uncertain":
            unresolved += 1
        cells[truth, prediction] += 1
    n = len(s["values"])
    limits = s["scope"]["thresholds"]
    rows = []
    for label in labels:
        hits = cells[label, label]
        predicted = sum(cells[x, label] for x in labels + ["Uncertain"])
        actual = sum(cells[label, x] for x in labels)
        rows.append(
            dict(
                label=label,
                actual=actual,
                predicted=predicted,
                hits=hits,
                precision_lower=lower(hits, predicted),
                recall_lower=lower(hits, actual),
            )
        )
    holds = []
    if n < limits["minimum"]:
        holds.append("Insufficient cohort size")
    if unresolved:
        holds.append("Unresolved clinical findings")
    if agree * 10000 < limits["agreement"] * n:
        holds.append("Low independent agreement")
    for row in rows:
        if row["actual"] < limits["per_class"]:
            holds.append(row["label"] + " has too few reference cases")
        for metric in ("precision", "recall"):
            if row[metric + "_lower"] < limits[metric]:
                holds.append(row["label"] + " " + metric + " below threshold")
    return dict(
        cases=n,
        agreed=agree,
        unresolved=unresolved,
        by_class=rows,
        confusion={x: {y: cells[x, y] for y in labels} for x in labels + ["Uncertain"]},
        threshold_met=not holds,
        holds=holds,
    )


def pending(s):
    return [
        key
        for key, r in s["reviews"].items()
        if key not in s["resolutions"]
        and r["reader1"]["label"] != r["reader2"]["label"]
    ]


def report(s):
    return dict(
        scope=s["scope"],
        study=s["id"],
        results=s["metrics"],
        review_digest=digest([s["reviews"], s["resolutions"]]),
        approval_digest=digest(
            [
                {k: v for k, v in s["assigned"].items() if k != "compliance"},
                s.get("approval"),
                s.get("acceptance"),
            ]
        ),
        purpose="Retrospective validation only",
    )


def verify(s, packet, t):
    scope = s["scope"]
    require(
        not scope["synthetic"]
        and s["phase"] == "Accepted"
        and s["metrics"]["threshold_met"]
    )
    r = iq_bridge.verify(packet, scope["tenant"], t)
    require(r["scope"] == digest(report(s)) and r["product"] == scope["product"])
    iq_qualification.validate(r["product"], r["qualification"])
    if r["product"] == "Quality":
        require(r["qualification"]["versions"] == digest(scope["version"]))
        require(r["qualification"]["actual"] == scope["cohort"])
    require(
        dt.date.fromisoformat(r["issued"]) >= dt.date.fromisoformat(s["accepted_on"])
    )
    return r["expires"]


def change(s, p, actor, role, t, tenant, demo):
    op = p["action"]
    if op == "read":
        require(role in READERS)
    else:
        require(role == ROLES[op], "Wrong study role")
    if op == "open":
        require(s is None)
        s = freeze(p, actor, t, tenant, demo)
        require(payer_origin.permitted(s["scope"], role, actor))
    else:
        require(s and s["phase"] != "Stopped" and s["scope"]["tenant"] == tenant)
        require(
            payer_origin.permitted(s["scope"], role, actor)
            and (not demo or s["scope"]["synthetic"])
            and digest(s["scope"]) == s["id"]
            and digest(s["values"]) == s["scope"]["predictions"]
        )
        if op != "stop":
            require(
                s["scope"]["image"] == os.getenv("IMAGE", "local"),
                "Study build changed",
            )
            require(
                s["assigned"].get(role, actor) == actor
                and all(v != actor or k == role for k, v in s["assigned"].items()),
                "Independent reviewer required",
            )
            s["assigned"][role] = actor
        if op not in ("stop", "milestone", "receipt"):
            require(
                payer_program.review_allowed(s, t),
                "Review prerequisites missing or expired",
            )
        if op == "approve":
            require(s["phase"] == "Protocol")
            s.update(phase="Reading", approval=population.token(p["ticket"]))
        elif op in ("read", "resolve"):
            key = p["member"]
            require(key in s["values"])
            label = p["label"]
            require(label in LABELS[s["scope"]["product"]] + ["Uncertain"])
            result = dict(label=label, ticket=population.token(p["ticket"]))
            if op == "read":
                require(s["phase"] == "Reading")
                pair = s["reviews"].setdefault(key, {})
                require(role not in pair)
                pair[role] = result
                if sum(map(len, s["reviews"].values())) == 2 * len(s["values"]):
                    s["phase"] = "Adjudication"
            else:
                require(s["phase"] == "Adjudication" and key in pending(s))
                s["resolutions"][key] = result
            if s["phase"] == "Adjudication" and not pending(s):
                s["metrics"] = metrics(s)
                s["phase"] = (
                    "Decision"
                    if s["metrics"]["threshold_met"] and not s["scope"]["synthetic"]
                    else "Held"
                )
        elif op == "accept":
            require(
                not payer_exchange.followup(s, t)
                and s["phase"] == "Decision"
                and s["metrics"]["threshold_met"]
                and not s["scope"]["synthetic"]
            )
            s.update(
                phase="Accepted",
                acceptance=population.token(p["ticket"]),
                accepted_on=str(t),
            )
        elif op == "evidence":
            packet = p["packet"]
            verify(s, packet, t)
            if s.get("packet"):
                require(
                    iq_bridge.signed(packet)["issued"]
                    > iq_bridge.signed(s["packet"])["issued"]
                )
            s["packet"] = packet
        elif op == "milestone":
            payer_program.record(s, p["packet"], t)
        elif op == "receipt":
            payer_program.reconcile(s, p["packet"], t)
        elif op in ("provider", "confirm_provider"):
            require(
                not s["scope"]["synthetic"]
                and s["phase"] in ("Reading", "Adjudication", "Decision")
            )
            if op == "provider":
                grant = payer_exchange.permit(p["packet"], tenant, s, actor, t)
                payer_exchange.refresh(s, grant, t)
            else:
                task = s["provider_tasks"][p["key"]]
                require(
                    task["status"] == "completed"
                    and task["documents"]
                    and not task.get("reviewed")
                )
                task["reviewed"] = dict(
                    ticket=population.token(p["ticket"]),
                    day=str(t),
                    evidence=digest(task["documents"]),
                )
        elif op == "stop":
            s.update(phase="Stopped", withdrawal=population.token(p["ticket"]))
    audit = s["audit"]
    item = dict(
        action=op,
        role=role,
        actor=actor,
        day=str(t),
        payload=digest(p),
        state=digest(
            {
                k: v
                for k, v in s.items()
                if k not in ("audit", "authorization", "provenance")
            }
        ),
        previous=audit[-1]["hash"] if audit else s["id"],
    )
    audit.append(dict(item, hash=digest(item)))
    return s


def view(s, role, actor, t):
    scope = s["scope"]
    if not payer_origin.permitted(scope, role, actor):
        return dict(restricted=True)
    limited = role in (*READERS, "adjudicator")
    result = dict(
        id=s["id"],
        phase=s["phase"],
        scope={
            k: v
            for k, v in scope.items()
            if not limited
            or k
            in ("year", "product", "target", "protocol", "plan", "version", "segment")
        },
        cases=len(s["values"]),
        labels=LABELS[scope["product"]] + ["Uncertain"],
        revision=len(s["audit"]),
    )
    if s["assigned"].get(role, actor) != actor or actor in [
        v for k, v in s["assigned"].items() if k != role
    ]:
        return dict(result, restricted=True)
    if s["phase"] not in (
        "Stopped",
        "Authorization hold",
    ) and not payer_program.review_allowed(s, t):
        result["phase"] = "Program hold"
        if limited:
            return result
    if result["phase"] in ("Stopped", "Authorization hold", "Program hold"):
        if not limited:
            result.update(
                program=payer_program.guidance(dict(s, phase=result["phase"]), t),
                task_status={},
                evidence="Evidence on hold",
            )
        return result
    if role in READERS and s["phase"] == "Reading":
        result["queue"] = [
            k for k in s["values"] if role not in s["reviews"].get(k, {})
        ]
    if role == "adjudicator" and s["phase"] == "Adjudication":
        result["queue"] = pending(s)
    if limited:
        return result
    result.update(
        reads=sum(map(len, s["reviews"].values())),
        resolved=len(s["resolutions"]),
        distribution=dict(Counter(s["values"].values())),
        evidence="Awaiting evidence",
        audit=s["audit"][-1]["hash"],
    )
    result["program"] = payer_program.guidance(s, t)
    result["roster_verified"] = True
    if role == "director":
        result["followups"] = payer_exchange.followup(s, t)
    result["document_count"] = sum(
        len(v.get("documents", [])) for v in s.get("provider_tasks", {}).values()
    )
    result["task_status"] = dict(
        Counter(v["status"] for v in s.get("provider_tasks", {}).values())
    )
    if "metrics" in s:
        from payer_reports import allowed

        result.update(metrics=s["metrics"], can_export=allowed(s, t))
    if s.get("packet"):
        try:
            require(payer_program.review_allowed(s, t))
            result["evidence"] = "Internal packet verified until " + verify(
                s, s["packet"], t
            )
        except (ValueError, KeyError, TypeError):
            result["evidence"] = "Evidence on hold"
    return result
