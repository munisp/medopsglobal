"""Plan-supplied cohorts, comparable aggregates and scenario estimates. No clinical adjudication."""

from collections import defaultdict, Counter
import json, re
from cms_v28 import digest
from common import text, date, find, require, uid
from specialties import number, exact

ACTIONS = {"plan_load", "plan_review", "plan_follow"}
SEGMENTS = ("Commercial", "Medicare Advantage", "ACO", "Medicaid")
MODELS = ("V24", "Blend 1", "Blend 2", "V28")


def token(x):
    require(isinstance(x, str) and re.fullmatch("[A-Za-z0-9_.-]{1,64}", x))
    return x


def apply(s, op, p, actor, live, t):
    plans = s.setdefault("populations", [])
    if op == "plan_load":
        d = json.loads(text(p, "packet", 600000))
        extra = ""
        if "service_year" in d:
            require(re.fullmatch(r"[0-9]{4}", d["service_year"]))
            extra = " service_year"
        exact(
            d, "plan period segment benchmark benchmark_source versions members" + extra
        )
        for k in ("plan", "period", "benchmark_source", "versions"):
            token(d[k])
        require(d["segment"] in SEGMENTS)
        require(
            not any(
                x["plan"] == d["plan"] and x["period"] == d["period"] for x in plans
            ),
            "Duplicate plan period",
        )
        require(isinstance(d["members"], list) and 0 < len(d["members"]) <= 1000)
        number(d, "benchmark", 10000)
        seen = set()
        for m in d["members"]:
            if "next_event" in m:
                require(type(m["next_event"]) is bool)
            exact(
                m,
                "key provider seen prior current measures raf opportunity engagements contacts event_count observations"
                + (" next_event" if "next_event" in m else ""),
            )
            key = token(m["key"])
            require(key not in seen and type(m["seen"]) is bool)
            seen.add(key)
            token(m["provider"])
            for k in ("prior", "current"):
                require(
                    isinstance(m[k], list)
                    and len({token(a) for a in m[k]}) == len(m[k])
                )
            for k in ("raf", "opportunity"):
                require(isinstance(m[k], dict) and set(m[k]) == set(MODELS))
                for model in MODELS:
                    number(m[k], model, 100000000)
            number(m, "engagements", number(m, "contacts", 100000))
            number(m, "event_count", number(m, "observations", 100000))
            require(isinstance(m["measures"], dict))
            for name, result in m["measures"].items():
                token(name)
                require(result in ("Gap", "Met", "Excluded"))
        plans.append(
            dict(
                d,
                fingerprint=digest(d),
                id=uid(),
                author=actor,
                loaded=str(t),
                follow=[],
            )
        )
        return
    plan = find(plans, p)
    if op == "plan_review":
        require(
            not plan.get("reviewer")
            and (not live or actor != plan["author"])
            and text(p, "check") == "Verified"
        )
        plan.update(reviewer=actor, ticket=text(p, "ticket"))
        return
    require(plan.get("reviewer"))
    member = next((m for m in plan["members"] if m["key"] == text(p, "member")), None)
    require(
        member
        and p["result"]
        in ("Assigned", "Retrieved", "Unable", "Reviewed", "Do not contact")
    )
    require(
        not any(
            x["plan"] == plan["plan"]
            and any(
                f["key"] == member["key"] and f["result"] == "Do not contact"
                for f in x["follow"]
            )
            for x in plans
        ),
        "Contact suppressed",
    )
    plan["follow"].append(
        dict(
            key=member["key"],
            result=p["result"],
            ticket=text(p, "ticket"),
            actor=actor,
            day=str(t),
        )
    )


def report(plan, history):
    rows = plan["members"]
    providers = defaultdict(Counter)
    counts = Counter()
    queue = []
    progress = {r["key"]: r["result"] for r in plan["follow"]}
    past = defaultdict(Counter)
    for previous in history:
        if (
            previous["plan"] != plan["plan"]
            or previous["segment"] != plan["segment"]
            or not previous.get("reviewer")
        ):
            continue
        if not (
            re.fullmatch(r"[0-9]{4}", previous["period"])
            and re.fullmatch(r"[0-9]{4}", plan["period"])
            and previous["period"] < plan["period"]
        ):
            continue
        for m in previous["members"]:
            key = (m["provider"], m["seen"], bool(m["event_count"]))
            if "next_event" in m:
                past[key]["cases"] += 1
                past[key]["events"] += int(m["next_event"])
            for name, result in m["measures"].items():
                if result in ("Met", "Gap"):
                    past[m["provider"], name][result] += 1
    for m in rows:
        for name, v in m["measures"].items():
            providers[(m["provider"], name)][v] += 1
    quality = []
    for (provider, name), v in sorted(providers.items()):
        denom = v["Met"] + v["Gap"]
        bps = v["Met"] * 10000 // denom if denom else None
        quality.append(
            dict(
                provider=provider,
                measure=name,
                met=v["Met"],
                eligible=denom,
                excluded=v["Excluded"],
                bps=bps,
                review=bool(denom >= 10 and bps + 1000 < plan["benchmark"]),
            )
        )
    for m in rows:
        missing = sorted(set(m["prior"]) - set(m["current"]))
        gaps = [k for k, v in m["measures"].items() if v == "Gap"]
        engagement = (m["engagements"] + 1) / (m["contacts"] + 2)
        # Leave the open observation out of its provider comparison.
        priorities = {
            k: round(
                100
                * engagement
                * (providers[m["provider"], k]["Met"] + 1)
                / (
                    providers[m["provider"], k]["Met"]
                    + providers[m["provider"], k]["Gap"]
                    + 1
                ),
                1,
            )
            for k in gaps
        }
        for k in gaps:
            historical = past[m["provider"], k]
            if historical.total():
                priorities[k] = round(
                    100
                    * engagement
                    * (historical["Met"] + 1)
                    / (historical.total() + 2),
                    1,
                )
        pool = past[m["provider"], m["seen"], bool(m["event_count"])]
        estimate = (
            round(100 * (pool["events"] + 1) / (pool["cases"] + 2), 1)
            if pool["cases"] >= 30
            else None
        )
        state = progress.get(m["key"], "Open")
        counts["Seen" if m["seen"] else "Not seen"] += 1
        counts["Prior categories"] += len(m["prior"])
        counts["Current categories"] += len(m["current"])
        counts["Recapture candidates"] += len(missing)
        counts["Members with gaps"] += int(bool(gaps))
        counts["Members with events"] += int(m["event_count"] > 0)
        counts["Events"] += m["event_count"]
        counts["Contacts"] += m["contacts"]
        counts["Engagements"] += m["engagements"]
        if gaps or missing or not m["seen"]:
            counts[state] += 1
            queue.append(
                dict(
                    estimate=estimate,
                    training=pool["cases"],
                    member=m["key"],
                    provider=m["provider"],
                    state=state,
                    not_seen=not m["seen"],
                    recapture=missing,
                    priority=priorities,
                    amount=m["opportunity"],
                    event_rate=(
                        round(100 * m["event_count"] / m["observations"], 1)
                        if m["observations"]
                        else None
                    ),
                )
            )
    if not plan.get("reviewer"):
        return dict(
            id=plan["id"],
            plan=plan["plan"],
            period=plan["period"],
            segment=plan["segment"],
            versions=plan["versions"],
            source=plan["benchmark_source"],
            benchmark=plan["benchmark"],
            pending=True,
            count=len(rows),
            members=rows,
        )
    kpi = {
        k: counts[k]
        for k in (
            "Seen",
            "Not seen",
            "Prior categories",
            "Current categories",
            "Recapture candidates",
            "Members with gaps",
            "Members with events",
            "Events",
            "Contacts",
            "Engagements",
            "Open",
            "Assigned",
            "Retrieved",
            "Unable",
            "Reviewed",
            "Do not contact",
        )
    }
    kpi.update(
        {
            "Members": len(rows),
            "Providers": len({m["provider"] for m in rows}),
            "Measure groups": len(quality),
            "Provider flags": sum(x["review"] for x in quality),
            "Eligible": sum(x["eligible"] for x in quality),
            "Met": sum(x["met"] for x in quality),
            "Excluded": sum(x["excluded"] for x in quality),
            "Queue size": len(queue),
        }
    )
    kpi["Measure gaps"] = kpi["Eligible"] - kpi["Met"]
    for model in MODELS:
        kpi[model + " mean RAF"] = round(
            sum(m["raf"][model] for m in rows) / len(rows) / 10000, 4
        )
        kpi[model + " scenario USD"] = round(
            sum(m["opportunity"][model] for m in rows) / 100, 2
        )
    return dict(
        id=plan["id"],
        plan=plan["plan"],
        period=plan["period"],
        segment=plan["segment"],
        source=plan["benchmark_source"],
        benchmark=plan["benchmark"],
        versions=plan["versions"],
        quality=quality,
        queue=queue,
        kpi=kpi,
    )


def dashboard(s):
    plans = s.get("populations", [])
    suppressed = {
        (p["plan"], f["key"])
        for p in plans
        for f in p["follow"]
        if f["result"] == "Do not contact"
    }
    results = []
    for i, plan in enumerate(plans):
        result = report(plan, plans[:i])
        for m in result.get("queue", []):
            if (plan["plan"], m["member"]) in suppressed and m[
                "state"
            ] != "Do not contact":
                result["kpi"][m["state"]] -= 1
                m["state"] = "Do not contact"
                result["kpi"][m["state"]] += 1
        result.update(
            service_year=plan.get("service_year", plan["period"]),
            runs=plan.get("runs", []),
            fingerprint=plan.get("fingerprint"),
        )
        if plan.get("measurement"):
            result["input_review"] = dict(
                reference=plan["source_ticket"], **plan["measurement"]
            )
        results.append(result)
    return results
