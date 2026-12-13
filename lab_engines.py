"""No production transport, patient store, live signing or external inference."""

import datetime as dt, sqlite3, random, copy
from collections import Counter
from functools import lru_cache
from cms_v28 import digest
import lab_review
import regulatory, x12, analytic_lab, command_agents, domain, pop_data, pop_engine
from common import require

DAY = dt.date(2026, 1, 1)


def clearing(events):
    hubs = Counter()
    seen = set()
    receipts = []
    rejected = blocked = 0

    def send(e, approved):
        nonlocal blocked
        if not approved:
            blocked += 1
            return
        if e["claim"] in seen:
            return
        seen.add(e["claim"])
        receipts.append(dict(id=e["claim"], approved=approved, hub=e["hub"]))

    guides = Counter()

    def transact(kind, segments):
        wire = x12.assemble(
            kind, "SIMCLINIC", "SIMHUB", 1 + sum(guides.values()), segments, when=DAY
        )
        isa, tx, _ = x12.parse(wire)
        require(isa[15] == "T" and tx[0][0] == kind)
        guides[kind] += 1
        return wire

    for i, e in enumerate(events):
        # Synthetic structural loopback, never route an envelope.
        hl = [["HL", "1", "", "20"], ["NM1", "PR", "2", "PLAN" + str(e["payer"])]]
        ref = e["claim"]
        amount = "%.2f" % (e["allowed"] / 100)
        transact("270", hl + [["TRN", "1", ref], ["EQ", "30"]])
        transact("271", hl + [["EB", "1"]])
        transact("278", hl + [["REF", "D9", ref]])
        kind = "837I" if e["specialty"] == "Rehabilitation" else "837P"
        segments = (
            [["BHT", "0019", "00", ref]]
            + hl
            + [
                ["CLM", ref, amount],
                ["SV2" if kind == "837I" else "SV1", "SIM", amount],
            ]
        )
        wire = transact(kind, segments)
        if e["defect"] or i % 17 == 0:
            try:
                x12.parse(wire.split("SE*")[0])
            except x12.ValidationError:
                rejected += 1
            else:
                raise ValueError("Expected control failure")
            transact("999", [["AK1", "HC", "1"], ["AK9", "R"]])
            wire = transact(kind, segments)
        send(e, False)
        send(e, True)
        send(e, True)
        hubs[e["hub"]] += 1
        transact("999", [["AK1", "HC", "1"], ["AK9", "A"]])
        transact("277CA", hl + [["STC", "A1"]])
        transact("276", hl + [["TRN", "1", ref]])
        transact("277", hl + [["STC", "F2" if e["denied"] else "F1"]])
        paid = "%.2f" % (e["paid"] / 100)
        transact(
            "835",
            [
                ["BPR", "I", paid, "C", "ACH"],
                ["TRN", "1", ref, "SIM"],
                ["CLP", ref, "4" if not e["paid"] else "1", amount, paid],
            ],
        )
    require(len(receipts) == len(events))
    return dict(
        hubs=dict(hubs),
        guides=dict(guides),
        rejected_then_corrected=rejected,
        blocked=blocked,
        unauthorized=sum(not x["approved"] for x in receipts),
        receipts=len(receipts),
        journal=digest(receipts),
    )


def regulator():
    history = []
    for product, steps in [
        ("Risk", ["999", "277CA", "MAO-002"]),
        ("Quality", ["IDSS import", "IDSS submission"]),
    ]:
        try:
            regulatory.receipt_stage(product, "Handoff", steps[-1], "Accepted")
        except ValueError:
            pass
        else:
            raise ValueError("Out of order receipt")
        for attempt in (1, 2):
            state = "Handoff"
            for stage in steps:
                result = (
                    "Rejected" if attempt == 1 and stage == steps[-1] else "Accepted"
                )
                state = regulatory.receipt_stage(product, state, stage, result)
                history.append(
                    dict(product=product, attempt=attempt, stage=stage, state=state)
                )
            require(state == ("Rejected" if attempt == 1 else "Accepted"))
    return dict(
        events=history, rejected=2, corrected=2, accepted=2, out_of_order_blocked=2
    )


def clinical(p):
    rng = random.Random(p["seed"])
    plan, packet = copy.deepcopy(pop_data.demo())
    for ctx in packet["context"].values():
        ctx["signals"] = [
            s
            for s in ctx["signals"]
            if s["direction"] != "support" or rng.randrange(100) < p["support_pct"]
        ]
    result = pop_engine.analyze(plan, packet)
    labels = {r["id"]: r["validated"] for r in pop_data.sample(96, 14)}
    selected = result["queue"]
    findings = [
        (r["target"] in labels[r["member"]]) == (r["kind"] == "Discovery")
        for r in selected
    ]
    # Fictional measure only. Hold out noneligible cases before computing the rate.
    eligible = [m for m in plan["members"] if m["observations"] > 0]
    met = sum(m["measures"]["SIM-Q"] == "Met" for m in eligible)
    require(met == sum(m["observations"] >= 3 for m in eligible))
    priority = lab_review.score(selected, labels)
    charts = {k: lab_review.timeline(k, ctx) for k, ctx in packet["context"].items()}
    examples = [
        dict(
            member=q["member"],
            target=q["target"],
            priority=lab_review.prioritize(q),
            events=charts[q["member"]],
        )
        for q in selected[:3]
    ]
    plan.update(pi=dict(result=result), reviewer="synthetic")
    return plan, dict(
        members=len(labels),
        reviewed=len(findings),
        priority=priority["priority"],
        priority_correct=priority["priority_correct"],
        deferred=len(selected) - priority["priority"],
        chart_events=sum(map(len, charts.values())),
        examples=examples,
        correct=sum(findings),
        route=result["guard"]["mode"],
        measure="SIM-Q",
        excluded=len(labels) - len(eligible),
        eligible=len(eligible),
        met=met,
        gaps=len(eligible) - met,
    )


@lru_cache(1)
def demo():
    return analytic_lab.demo()


def agents(events, plan):
    state = domain.blank()
    for e in events:
        domain.apply(
            state,
            "new",
            dict(
                name=e["claim"],
                payer="Plan " + str(e["payer"]),
                reason="Authorization" if e["denied"] else "Documentation",
                amount="%.2f" % (e["allowed"] / 100),
                due="2026-02-01",
                owner="Team" + str(e["hub"]),
            ),
            DAY,
        )
        row = state["items"][-1]
        row["id"] = e["claim"]
        if e["paid"]:
            domain.apply(
                state,
                "payment",
                dict(
                    id=row["id"], ref="R" + row["id"], amount="%.2f" % (e["paid"] / 100)
                ),
                DAY,
            )
    state["populations"] = [plan]
    context = command_agents.inputs(
        state, DAY, "simulation", ["Risk", "Revenue", "Integrity", "Quality"], False
    )
    before = copy.deepcopy(state)
    reports = command_agents.run(context, demo(), False)
    require(len(reports) == 12)
    return dict(
        changes=int(state != before),
        agents={
            k: dict(status=r["status"], summary=r["summary"], action=r["action"])
            for k, r in reports.items()
        },
    )


def cash(p, market, payer):
    base = demo()["twin"]
    inputs = dict(
        base,
        staff=p["staff"],
        inflow=p["inflow"],
        lag=min(90, p["lag"] + p["outage_days"]),
        denial_bps=round(10000 * payer["denied"] / market["claims"]),
        appeal_bps=p["appeal_bps"],
    )
    return dict(
        inputs=inputs,
        **analytic_lab.cashflow(inputs, paths=min(p["paths"], 2000), seed=p["seed"])
    )


def recovery(p, events):
    # Synthetic incident clock, independent SQLite checkpoint and journal replay.
    db = sqlite3.connect(":memory:")
    restored = sqlite3.connect(":memory:")
    try:
        db.execute("create table ledger(id text primary key, cents integer)")

        def apply(c, items):
            c.executemany(
                "insert into ledger values (?,?) on conflict(id) do nothing",
                [(e["claim"], e["paid"]) for e in items],
            )
            c.commit()

        apply(db, events[:60])
        db.backup(restored)
        apply(db, events[60:])
        for _ in range(2):
            apply(restored, events[60:])

        def read(c):
            return c.execute("select * from ledger order by id").fetchall()

        result = read(restored)
        require(read(db) == result)
        return dict(
            checkpoint=60,
            replayed=2 * (len(events) - 60),
            restored=len(result),
            duplicate_posts=len(result) - len({x[0] for x in result}),
            reconciled=sum(v for k, v in result) == sum(e["paid"] for e in events),
            core_down=p["core_down"],
            analytics_down=p["analytics_down"],
            rpo=p["backup_seconds"],
            rto=p["restore_seconds"],
        )
    finally:
        db.close()
        restored.close()
