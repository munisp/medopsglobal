"""Attach one immutable analysis per reviewed plan. Derived tasks have no filing authority."""

import json, os, datetime as dt
from common import require, text, find
from cms_v28 import digest
import population, pop_engine, iq_bridge, iq_operations, model_router

ACTIONS = {"pi_demo", "pi_import", "pi_simulate", "pi_refer", "pi_close"}


def approved(s, plan, tenant, t, envelope):
    r = iq_operations.payload(envelope, tenant, t, "population-intelligence")
    approved = iq_bridge.verify(s["product_evidence"]["Risk"]["packet"], tenant, t)
    packet = r["data"]
    require(
        approved["product"] == "Risk"
        and approved.get("qualification")
        and r["rights"] == approved["evidence"]["benchmark_rights"]
        and r["approved"] is True
        and r["validation_reference"]
        and r["reviewer"] != r["owner"]
        and text(r, "owner")
        and text(r, "reviewer")
    )
    require(
        packet["synthetic"] is False
        and not any(k.startswith("SIM") for k in packet["model"]["codes"])
        and not plan["plan"].startswith("SIM-")
    )
    require(
        packet["validation"]["pairs"] >= 100
        and 0
        <= packet["validation"]["brier"]
        < packet["validation"]["baseline_brier"]
        <= 1
    )
    require(packet["cohort"] == plan["fingerprint"])
    require(
        all(
            dt.date.fromisoformat(v["day"]) <= t
            for x in packet["context"].values()
            for v in x["signals"]
        ),
        "Future evidence date",
    )
    return packet


def check(s, plan, tenant, t, live):
    if live and plan.get("pi"):
        info = plan["pi"]
        try:
            data = approved(s, plan, tenant, t, info["envelope"])
            require(digest(data) == info["hash"])
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError(
                "Population reference expired or changed. Renew matching approval."
            ) from None


def apply(s, op, p, actor, live, t, tenant, roles):
    ticket = text(p, "ticket")
    if op == "pi_demo":
        require(not live and os.getenv("MODE") != "deployed", "Synthetic sandbox only")
        from pop_data import demo

        cohort, packet = demo()
        population.apply(
            s, "plan_load", dict(packet=json.dumps(cohort)), actor, False, t
        )
        plan = s["populations"][-1]
        population.apply(
            s,
            "plan_review",
            dict(id=plan["id"], ticket=ticket, check="Verified"),
            actor,
            False,
            t,
        )
    else:
        plan = find(s.get("populations", []), p)
        require(plan.get("reviewer"))
    audit = dict(actor=actor, day=str(t), ticket=ticket)
    if op in ("pi_import", "pi_demo"):
        envelope = None
        if op == "pi_import":
            raw = json.loads(text(p, "packet", 2300000))
            if live:
                envelope = raw
                packet = approved(s, plan, tenant, t, envelope)
                require(actor != plan["author"])
            else:
                require(raw["synthetic"] is True and plan["plan"].startswith("SIM-"))
                packet = raw
        require(
            packet["cohort"] == plan["fingerprint"]
            and text(packet, "source")
            and 0.01 <= packet["threshold"] <= 1
        )
        h = digest(packet)
        if plan.get("pi"):
            require(
                live and h == plan["pi"]["hash"],
                "Only an identical analysis can be renewed",
            )
            plan["pi"].update(envelope=envelope, renewal=audit)
            return
        require(
            not plan.get("signoffs", {}).get("Risk"),
            "Reopen risk report before adding analyses",
        )
        result = pop_engine.analyze(plan, packet)
        plan["pi"] = dict(
            result=result,
            envelope=envelope,
            hash=h,
            created=audit,
            scenarios=[],
            referrals={},
        )
        return
    check(s, plan, tenant, t, live)
    pi = plan["pi"]
    if op == "pi_simulate":
        scenario = pop_engine.sensitivity(
            plan["members"], int(p["blend"]), int(p["stress"])
        )
        pi["scenarios"].append(dict(**audit, **scenario))
        return
    import pathways

    task = find(
        list(pathways.work(plan, "Risk", pathways.evidence(s, tenant, t), t)),
        dict(id=text(p, "task")),
    )
    require(
        task["kind"] == "Discovery"
        and task["state"] == "Reviewed"
        and task["result"] in ("Evidence confirmed", "Unable to verify")
    )
    require(not live or "clinical_reviewer" in roles, "Clinical reviewer required")
    refs = pi["referrals"]
    key = task["id"]
    if op == "pi_refer":
        require(
            not any(
                f["key"] == task["member"] and f["result"] == "Do not contact"
                for d in s["populations"]
                if d["plan"] == plan["plan"]
                for f in d["follow"]
            ),
            "Contact suppressed",
        )
        require(key not in refs and p["check"] == "Authorized")
        refs[key] = dict(**audit, state="Clinical review requested")
    else:
        require(
            key in refs
            and "closure" not in refs[key]
            and p["decision"] in ("Reviewed", "Declined", "Cancelled")
        )
        refs[key].update(state=p["decision"], closure=audit)


def guide(task):
    """No codes, names, identifiers, records, notes, or raw model prose."""
    options = [
        "Check contradictory evidence",
        "Review primary source",
        "Verify service dates",
    ]
    signals = dict(
        kind=task["kind"],
        conflict=task["signal"]["conflict"],
        has_support=any(
            v["direction"] == "support" for v in task["signal"]["evidence"]
        ),
    )
    answer, votes = model_router.consensus(
        "Select the first administrative evidence review step. Do not diagnose or suggest coding.",
        signals,
        dict(first=options),
    )
    first = answer["first"] if answer else options[0 if signals["conflict"] else 1]
    return dict(
        steps=[first] + [v for v in options if v != first],
        votes=votes,
        source="Model consensus" if answer else "Reference checklist",
    )
