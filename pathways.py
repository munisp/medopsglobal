"""Tenant-scoped Risk and Quality review, remeasurement, authorization and handoff."""

import json, datetime as dt
from collections import Counter, defaultdict
from copy import deepcopy
from common import require, text, find, date
from cms_v28 import digest
import pop_review
import population, iq_bridge, iq_operations
from plan_pipeline import compile_plan
from specialties import exact

ACTIONS = {
    "rq_import",
    "rq_assign",
    "rq_propose",
    "rq_review",
    "rq_sign",
    "rq_export",
    "rq_receipt",
    "rq_reopen",
}
AREAS = ("Risk", "Quality")


def ingest(s, p, actor, live, t, tenant):
    data = json.loads(text(p, "packet", 1800000))
    exact(data, "document cohort scores")
    doc = data["document"]
    cohort = compile_plan(doc)
    require(digest(cohort) == data["cohort"], "Compiled cohort differs from input")
    population.apply(
        s,
        "plan_load",
        dict(packet=json.dumps(cohort, separators=(",", ":"))),
        actor,
        live,
        t,
    )
    plan = s["populations"][-1]
    plan["measurement"] = {k: v for k, v in doc.items() if k != "plan"}
    if data["scores"] is not None:
        iq_bridge.stage_scores(
            plan,
            dict(packet=json.dumps(data["scores"], separators=(",", ":"))),
            actor,
            live,
            t,
            tenant,
            text(p, "ticket"),
        )
    plan["source_ticket"] = text(p, "ticket")


def source(plan):
    return {
        k: plan[k]
        for k in (
            "plan",
            "segment",
            "period",
            "versions",
            "service_year",
            "benchmark",
            "benchmark_source",
            "members",
        )
        if k in plan
    }


def scores(plan):
    latest = plan.get("runs", [])
    return latest[-1] if latest and latest[-1].get("decision") == "Reconciled" else None


def candidates(plan, area):
    run = scores(plan)
    computed = {r["member"]: r for r in run["results"]} if run else {}
    if area == "Risk" and plan.get("pi"):
        members = {m["key"]: m["provider"] for m in plan["members"]}
        for q in plan["pi"]["result"]["queue"]:
            ident = digest([plan["id"], area, q["member"], q["kind"], q["target"]])[:24]
            yield dict(
                id=ident,
                member=q["member"],
                provider=members[q["member"]],
                kind=q["kind"],
                target=q["target"],
                signal=q,
            )
    for m in plan["members"]:
        targets = []
        if area == "Quality":
            targets = [("Measure", k) for k, v in m["measures"].items() if v == "Gap"]
        else:
            targets = [
                ("Recapture", k) for k in sorted(set(m["prior"]) - set(m["current"]))
            ]
            if not m["seen"]:
                targets.append(("Visit", "Not seen"))
            if m["key"] in computed and computed[m["key"]]["delta"]:
                targets.append(("Variance", "V28"))
        for kind, target in targets:
            ident = digest([plan["id"], area, m["key"], kind, target])[:24]
            yield dict(
                id=ident,
                member=m["key"],
                provider=m["provider"],
                kind=kind,
                target=target,
            )


def validate_release(s, plan, area, tenant, t):
    if area == "Risk":
        pop_review.check(s, plan, tenant, t, True)
    iq_operations.current(s, area, tenant, t)
    r = iq_bridge.verify(s["product_evidence"][area]["packet"], tenant, t)
    require(r.get("qualification"), "Product qualification required")
    if area == "Quality":
        require(
            r["qualification"]["versions"] == digest(plan["versions"]),
            "Measure version outside approval",
        )
    return digest(r)


def evidence(s, tenant, t):
    return {
        x["id"]: x
        for x in iq_bridge.dashboard(s, tenant, t, {"issue": ""})["links"]
        if x["state"] == "Accept evidence"
    }


def work(plan, area, links, t):
    records = plan.get("work", {})
    for base in candidates(plan, area):
        row = {**base, **records.get(base["id"], {})}
        row.setdefault("state", "Open")
        if (
            row.get("link")
            and row["link"] not in links
            and row["state"] in ("Submitted", "Reviewed")
        ):
            row["state"] = "Held"
        row["overdue"] = row["state"] != "Reviewed" and row.get(
            "due", "9999-12-31"
        ) < str(t)
        yield row


def remeasure(plan, entries):
    if not entries:
        return plan["members"]
    doc = deepcopy(plan["measurement"])
    doc["plan"] = deepcopy(source(plan))
    for m in doc["plan"]["members"]:
        m["measures"] = {}
    doc["observations"].extend(entries)
    return compile_plan(doc)["members"]


def measure_totals(members):
    counts = defaultdict(Counter)
    for m in members:
        for k, v in m["measures"].items():
            counts[m["provider"], k][v] += 1
    rows = []
    for (provider, measure), c in sorted(counts.items()):
        n = c["Met"] + c["Gap"]
        rows.append(
            dict(
                provider=provider,
                measure=measure,
                eligible=n,
                met=c["Met"],
                gaps=c["Gap"],
                excluded=c["Excluded"],
                bps=10000 * c["Met"] // n if n else None,
            )
        )
    return rows


def summary(plan, area, links, t):
    tasks = list(work(plan, area, links, t))
    rows = plan["members"]
    if area == "Quality":
        new = [
            event
            for x in tasks
            if x["state"] == "Reviewed"
            for event in x.get("observations", [])
        ]
        updated = remeasure(plan, new)
        details = dict(
            baseline=measure_totals(rows),
            current=measure_totals(updated),
            new_events=len(new),
        )
        results = {m["key"]: m["measures"] for m in updated}
        if plan.get("measurement"):
            meta = plan["measurement"]
            details.update(
                start=meta["start"], end=meta["end"], rules_digest=digest(meta["rules"])
            )
            index = defaultdict(list)
            for obs in meta["observations"] + new:
                if date(meta, "start") <= date(obs, "day") <= date(meta, "end"):
                    index[obs["member"], obs["event"]].append(obs["id"])
            rules = {r["measure"]: r for r in meta["rules"]}
            for task in tasks:
                rule = rules[task["target"]]
                task["trace"] = {
                    k: [ref for code in rule[k] for ref in index[task["member"], code]]
                    for k in ("denominator", "exclude", "numerator")
                }
                task["minimum"] = rule["minimum"]
                task["qualifying_events"] = rule["numerator"]
        for task in tasks:
            task["observed"] = results[task["member"]].get(
                task["target"], "Outside denominator"
            )
    else:
        run = scores(plan)
        diffs = {x["member"]: x for x in run["results"]} if run else {}
        details = dict(
            scenarios=[
                dict(
                    model=k,
                    mean_raf=round(
                        sum(m["raf"][k] for m in rows) / len(rows) / 10000, 4
                    ),
                    opportunity_cents=sum(m["opportunity"][k] for m in rows),
                )
                for k in population.MODELS
            ],
            calculation=run["digest"] if run else None,
            scoring_review=(
                {k: run[k] for k in ("reviewer", "reviewed", "reference", "inputs")}
                if run
                else None
            ),
            score_rows=[
                dict(
                    member=v["member"],
                    segment=v["segment"],
                    hcc=v["hcc"],
                    calculated=v["calculated"],
                    delta=v["delta"],
                )
                for v in diffs.values()
            ],
            variance_count=sum(bool(v["delta"]) for v in diffs.values()),
            net_delta=sum(v["delta"] for v in diffs.values()) if run else None,
        )
        if plan.get("pi"):
            details["analysis_digest"] = plan["pi"]["hash"]
        for task in tasks:
            if task["kind"] == "Variance":
                task["comparison"] = diffs[task["member"]]
    return tasks, details


def report(plan, area, tasks, details, tenant):
    return dict(
        tenant=tenant,
        product=area,
        plan=plan["plan"],
        period=plan["period"],
        segment=plan["segment"],
        versions=plan["versions"],
        cohort=plan["fingerprint"],
        input_review=plan["ticket"],
        outcomes=dict(Counter(x["result"] for x in tasks if x["state"] == "Reviewed")),
        input_reviewer=plan["reviewer"],
        input_source=plan.get("source_ticket"),
        measurement=(
            digest(plan["measurement"])
            if area == "Quality" and plan.get("measurement")
            else None
        ),
        details=details,
        items=[{k: v for k, v in x.items() if k != "overdue"} for x in tasks],
        purpose="Internal review only. No coding, payment or certified reporting authority.",
    )


def ready(plan, area, tasks):
    if any(x["state"] != "Reviewed" for x in tasks):
        return "Complete outstanding reviews"
    if (
        area == "Risk"
        and (
            plan.get("runs")
            or (plan["period"] == "2026" and plan["segment"] == "Medicare Advantage")
        )
        and not scores(plan)
    ):
        return "Reconcile CMS scores"
    if area == "Quality" and not any(m["measures"] for m in plan["members"]):
        return "No measured members"
    return ""


def dashboard(s, tenant, t, live):
    links = evidence(s, tenant, t)
    suppressed = {
        (p["plan"], f["key"])
        for p in s.get("populations", [])
        for f in p["follow"]
        if f["result"] == "Do not contact"
    }
    out = []
    for plan in s.get("populations", []):
        if not plan.get("reviewer") or not plan.get("fingerprint"):
            continue
        for area in AREAS:
            tasks, details = summary(plan, area, links, t)
            issue = ready(plan, area, tasks)
            release = plan.get("signoffs", {}).get(area)
            approval = "sandbox"
            if live:
                try:
                    approval = validate_release(s, plan, area, tenant, t)
                except (ValueError, KeyError, TypeError):
                    issue = issue or "Current product qualification required"
            if release and (
                release["approval"] != approval
                or release["digest"]
                != digest(report(plan, area, tasks, details, tenant))
            ):
                issue = "Evidence or approval changed"
            for x in tasks:
                x["suppressed"] = (plan["plan"], x["member"]) in suppressed
            if area == "Risk" and plan.get("pi"):
                try:
                    pop_review.check(s, plan, tenant, t, live)
                    details["intelligence"] = {
                        k: plan["pi"][k]
                        for k in ("result", "scenarios", "referrals", "created")
                    }
                except ValueError:
                    tasks = [q for q in tasks if "signal" not in q]
                    issue = "Renew population reference"
            out.append(
                dict(
                    id=plan["id"],
                    product=area,
                    name=plan["plan"],
                    period=plan["period"],
                    segment=plan["segment"],
                    tasks=tasks,
                    details=details,
                    issue=issue,
                    release=release,
                    compiled=bool(plan.get("measurement")),
                )
            )
    return out


def apply(s, op, p, actor, live, t, tenant):
    if op == "rq_import":
        return ingest(s, p, actor, live, t, tenant)
    plan = find(s.get("populations", []), p)
    area = text(p, "product")
    require(area in AREAS and plan.get("reviewer") and plan.get("fingerprint"))
    if area == "Risk" and op != "rq_reopen":
        pop_review.check(s, plan, tenant, t, live)
    links = evidence(s, tenant, t)
    signoffs = plan.setdefault("signoffs", {})
    release = signoffs.get(area)
    ticket = text(p, "ticket")
    event = dict(actor=actor, action=op, day=str(t), ticket=ticket)
    if op == "rq_reopen":
        require(release)
        plan.setdefault("prior_signoffs", []).append(
            dict(product=area, release=signoffs.pop(area), reopened=event)
        )
        return
    if op in ("rq_sign", "rq_export", "rq_receipt"):
        tasks, details = summary(plan, area, links, t)
        issue = ready(plan, area, tasks)
        require(not issue, issue)
        approval = validate_release(s, plan, area, tenant, t) if live else "sandbox"
        artifact = report(plan, area, tasks, details, tenant)
        sha = digest(artifact)
        if op == "rq_sign":
            require(not release)
            require(
                not live
                or (
                    actor != plan["author"] and all(actor != x["owner"] for x in tasks)
                ),
                "Independent report approver required",
            )
            signoffs[area] = dict(**event, digest=sha, approval=approval, exports=[])
        else:
            require(
                release
                and release["digest"] == sha
                and release["approval"] == approval,
                "Reopen and review changed evidence",
            )
            if op == "rq_export":
                release["exports"].append(event)
            else:
                require(
                    release["exports"]
                    and "receipt" not in release
                    and text(p, "check") == sha
                )
                release["receipt"] = event
        return
    require(not release, "Reopen the signed report first")
    tasks = list(work(plan, area, links, t))
    task = find(tasks, dict(id=text(p, "task")))
    records = plan.setdefault("work", {})
    row = records.setdefault(task["id"], dict(history=[]))
    state = task["state"]
    if op == "rq_assign":
        require(state in ("Open", "Assigned", "Returned", "Held", "Reviewed"))
        due = date(p, "due")
        require(t <= due <= t + dt.timedelta(days=365))
        owner = text(p, "owner", 100)
        event.update(owner=actor if owner == "@me" else owner, due=str(due))
        records[task["id"]] = dict(
            owner=event["owner"],
            due=str(due),
            state="Assigned",
            history=row["history"] + [event],
        )
        return
    if op == "rq_propose":
        require(
            state == "Assigned" and (not live or actor == row["owner"]),
            "Assigned operator required",
        )
        result = text(p, "result")
        require(
            result
            in (
                "No change",
                "Unable to verify",
                "Evidence confirmed",
                "New observation",
                "Variance explained",
            )
        )
        if result == "Evidence confirmed":
            link = links.get(text(p, "reference"))
            require(
                link
                and link["plan"] == plan["id"]
                and link["product"] == area
                and link["member"] == task["member"]
                and link["target"] == task["target"]
                and task["kind"] in ("Recapture", "Measure", "Discovery", "Integrity"),
                "Use a current accepted link for this item",
            )
            row["link"] = event["link"] = link["id"]
            event["provenance"] = {
                k: link[k] for k in ("source", "span", "reviewer", "reference", "stamp")
            }
        if result == "Variance explained":
            require(task["kind"] == "Variance")
        if result == "New observation":
            require(area == "Quality" and plan.get("measurement"))
            batch = json.loads(text(p, "reference", 20000))
            if isinstance(batch, dict):
                batch = [batch]
            require(isinstance(batch, list) and 1 <= len(batch) <= 100)
            meta = plan["measurement"]
            rule = next(r for r in meta["rules"] if r["measure"] == task["target"])
            prior = [
                item
                for other in records.values()
                if other["state"] in ("Submitted", "Reviewed")
                for item in other.get("observations", [])
            ]
            for x in batch:
                exact(x, "id event day")
                x["member"] = task["member"]
                require(
                    date(meta, "start") <= date(x, "day") <= min(t, date(meta, "end"))
                )
                require(
                    x["event"] in rule["numerator"]
                    and all(
                        x["event"] not in r["exclude"] + r["denominator"]
                        for r in meta["rules"]
                    ),
                    "Use a qualifying numerator event only",
                )
            remeasure(plan, prior + batch)
            row["observations"] = event["observations"] = batch
        elif result != "Evidence confirmed":
            event["reference"] = text(p, "reference", 100)
        row.update(state="Submitted", result=result, submitter=actor)
        event["result"] = result
    else:
        require(
            op == "rq_review"
            and state == "Submitted"
            and (not live or actor not in (row["submitter"], row["owner"])),
            "Separate reviewer required",
        )
        decision = text(p, "decision")
        require(decision in ("Accept", "Return"))
        event["decision"] = decision
        row.update(
            state="Reviewed" if decision == "Accept" else "Returned", reviewer=actor
        )
    row["history"].append(event)


def download(s, p, actor, t, tenant, live):
    plan = find(s["populations"], p)
    area = p["product"]
    release = plan["signoffs"][area]
    require(
        any(
            e["actor"] == actor and e["ticket"] == text(p, "ticket")
            for e in release["exports"]
        )
    )
    tasks, details = summary(plan, area, evidence(s, tenant, t), t)
    artifact = report(plan, area, tasks, details, tenant)
    require(
        not ready(plan, area, tasks)
        and digest(artifact) == release["digest"]
        and release["approval"]
        == (validate_release(s, plan, area, tenant, t) if live else "sandbox")
    )
    return dict(report=artifact, approval=release)
