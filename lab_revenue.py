"""Derived revenue-cycle trials on a 100-encounter slice, with explicit injected exceptions."""

from datetime import timedelta
from collections import Counter
import revenue_flow as flow, revenue_portfolio as rp
from common import require


def fixture(i, service, payer="Plan0", amount=10000):
    patient = "P" + str(i)
    rows = [
        dict(resourceType="Patient", id=patient),
        dict(
            resourceType="Coverage",
            id="C" + str(i),
            beneficiary=dict(reference="Patient/" + patient),
            status="active",
            payor=[dict(reference="Organization/" + payer)],
        ),
        dict(
            resourceType="Appointment",
            id="A" + str(i),
            participant=[dict(actor=dict(reference="Patient/" + patient))],
            status="booked",
            start=service + "T10:00:00Z",
        ),
    ]
    return dict(
        id="Lab" + str(i),
        site="Site" + str(i % 5),
        ehr="EHR" + str(i % 2),
        specialty="PT",
        code="SIM" + str(i),
        units=1,
        charge=amount * 2,
        phone_consent="Permission",
        bundle=dict(
            resourceType="Bundle",
            type="collection",
            entry=[dict(resource=x) for x in rows],
        ),
    )


def rates(i, payer="Plan0", amount=10000):
    return f"{payer},SIM{i},2020-01-01,2039-12-31,Schedule,Unit,{amount},10000,10000,yes,4,90,Note Plan\n"


HEADER = ",".join(rp.COLUMNS) + "\n"


def reply(s, kind, mismatch=False, short=0):
    if kind == "Eligibility" and s["phone_consent"] and int(s["id"][3:]) % 10 == 0:
        return dict(status="Unavailable")
    if kind in ("Eligibility", "Call"):
        return dict(
            status="Verified",
            active=not mismatch,
            remaining_units=4,
            deductible=0,
            coinsurance_bps=1000,
            copay=0,
            oop_remaining=s["allowed"],
            months=3,
        )
    if kind == "Chart":
        return dict(
            status="Retrieved",
            member=s["member"],
            evidence={"Note": "Ref1", "Plan": "Ref2"},
        )
    if kind == "Authorization":
        return {
            "status": "Approved",
            "from": s["service"],
            "through": s["service"],
            "approval": "Auth1",
            "units": 1,
        }
    if kind in ("Claim", "Appeal"):
        due = s["estimate"]["estimated"]
        cash = s["allowed"] - due - (short if kind == "Claim" else 0)
        return dict(
            status="Adjudicated",
            reason="Rate",
            cumulative_paid=cash,
            matched_deposits=cash,
            bank_reference="Bank",
            responsibility=due,
            other=0,
        )
    if kind == "Collection":
        return dict(status="Settled", amount=s["plan"][s["index"]])
    if kind == "Writeback":
        return dict(
            status="Recorded", task=flow.task(s, "Reconcile adjudication")["id"]
        )
    raise ValueError(kind)


def rehearse(sample, p):
    service = "2026-01-01"
    raw = HEADER + "".join(
        rates(i, "Plan" + str(x["payer"]), x["allowed"]) for i, x in enumerate(sample)
    )
    book = rp.ingest(raw)
    counts = Counter()
    encounters = []
    for i, x in enumerate(sample):
        now = service
        payer = "Plan" + str(x["payer"])
        s = flow.create(fixture(i, service, payer, x["allowed"]), book, "intake", now)
        short = x["allowed"] // 5 if i % 4 == 0 or x["denied"] else 0
        for step in range(20):
            k = s["state"]
            counts[k] += 1
            if k in ("Closed", "Held"):
                break
            if k.endswith("review"):
                flow.review(
                    s,
                    "approve",
                    dict(
                        ticket="Lab",
                        verified=True,
                        performed=True,
                        agreed=True,
                        months=3,
                        consent="Lab",
                    ),
                    "reviewer",
                    now,
                )
                continue
            job = flow.outbound(s)
            now = s.get("next_due", now)
            r = reply(s, k, x["features"]["eligibility_mismatch"] or x["defect"], short)
            flow.receive(
                s, dict(r, key=job["key"], receipt=f"R{i}-{step}"), book, None, now
            )
            if k == "Claim":
                encounters.append(
                    dict(
                        id=s["id"],
                        payer=payer,
                        site=s["site"],
                        ehr=s["ehr"],
                        service=service,
                        lines=[
                            dict(
                                code=s["code"],
                                units=1,
                                charge=s["charge"],
                                paid=s["paid"],
                                responsibility=s["responsibility"],
                                other=0,
                            )
                        ],
                    )
                )
        require(s["state"] in ("Held", "Closed"))
        if s["state"] == "Closed":
            require(s["paid"] + s["collected"] == s["allowed"])
            counts["recovered"] += s["recovered"]
            counts["patient_cash"] += s["collected"]
    summary = (
        rp.portfolio(
            book,
            encounters,
            service,
            p["proposal_bps"],
            p["pursuit_cost"],
            p["appeal_bps"],
        )
        if encounters
        else dict(sites=[], totals=dict(gap=0, delta=0), queue=[])
    )
    assigned = rp.assign(summary.pop("queue"), {"team": p["staff"]})
    require(
        counts["Closed"] + counts["Held"] == len(sample)
        and summary["totals"]["gap"] == counts["recovered"]
    )
    return dict(
        steps=dict(counts),
        **summary,
        assigned=sum(bool(x["owner"]) for x in assigned),
        unassigned=sum(not x["owner"] for x in assigned),
        top=assigned[:5],
        cases=len(sample),
    )
