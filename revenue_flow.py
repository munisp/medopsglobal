"""Supervised case lifecycle. Only references and amounts cross this interface."""

from datetime import timedelta
from cms_v28 import digest
from common import require
from revenue_portfolio import day, number, ref, match, estimate, reprice
import denial_model


def schedule(bundle):
    """Narrow R4 input profile with local relative references."""
    require(bundle["resourceType"] == "Bundle" and bundle["type"] == "collection")
    resources = {}
    for entry in bundle["entry"]:
        r = entry["resource"]
        kind = r["resourceType"]
        require(
            kind in ("Appointment", "Coverage", "Patient") and kind not in resources
        )
        resources[kind] = r
    patient = "Patient/" + ref(resources["Patient"]["id"])
    cov = resources["Coverage"]
    appt = resources["Appointment"]
    require(cov["status"] == "active" and cov["beneficiary"]["reference"] == patient)
    require(appt["status"] == "booked" and len(cov["payor"]) == 1)
    require(
        [
            x["actor"]["reference"]
            for x in appt["participant"]
            if x.get("actor", {}).get("reference", "").startswith("Patient/")
        ]
        == [patient]
    )
    prefix, org = cov["payor"][0]["reference"].split("/")
    require(prefix == "Organization")
    from datetime import datetime

    start = datetime.fromisoformat(appt["start"])
    require(start.tzinfo is not None)
    return dict(
        member=patient[8:],
        appointment=ref(appt["id"]),
        coverage=ref(cov["id"]),
        payer=ref(org),
        service=str(start.date()),
    )


def task(s, kind):
    return dict(
        resourceType="Task",
        id=digest([s["id"], kind, s["policy"]])[:48],
        status="requested",
        intent="order",
        code=dict(text=kind),
        focus=dict(reference="Appointment/" + s["appointment"]),
        **{"for": {"reference": "Patient/" + s["member"]}}
    )


def create(p, book, actor, now):
    a = schedule(p["bundle"])
    rule = match(book, a["payer"], p["code"], a["service"])
    count = number(p["units"], 1, rule["limit"])
    require(day(now) <= day(a["service"]))
    s = dict(
        **a,
        id=ref(p["id"]),
        site=ref(p["site"]),
        ehr=ref(p["ehr"]),
        specialty=ref(p["specialty"]),
        code=p["code"],
        units=count,
        charge=number(p["charge"], 1),
        policy=rule["id"],
        owner=actor,
        state="Eligibility",
        deadline=str(day(a["service"]) + timedelta(days=rule["filing_days"])),
        documents=rule["documents"],
        requires_auth=rule["authorization"],
        paid=0,
        recovered=0,
        receipts=[],
        phone_consent=ref(p["phone_consent"]) if p.get("phone_consent") else None
    )
    s["allowed"] = price(s, book)["allowed"]
    return s


def price(s, book):
    line = dict(
        code=s["code"],
        units=s["units"],
        charge=s["charge"],
        paid=s["paid"],
        responsibility=s.get("responsibility", 0),
        other=s.get("other", 0),
    )
    return reprice(
        book, dict(id=s["id"], payer=s["payer"], service=s["service"], lines=[line])
    )


def outbound(s):
    stage = s["state"]
    require(
        stage
        in (
            "Eligibility",
            "Call",
            "Chart",
            "Authorization",
            "Claim",
            "Appeal",
            "Collection",
            "Writeback",
        )
    )
    fields = "id payer coverage appointment service code units".split()
    body = {k: s[k] for k in fields}
    if stage == "Call":
        body.update(
            consent=s["phone_consent"], purpose="Verify benefits", handoff=s["owner"]
        )
    if stage in ("Chart", "Writeback"):
        body["task"] = task(
            s, "Request evidence" if stage == "Chart" else "Reconcile adjudication"
        )
    if stage == "Chart":
        body["requested"] = s["documents"]
    if stage in ("Authorization", "Claim", "Appeal"):
        body.update(evidence=s["evidence"], rule=s["policy"], review=s["review"])
    if stage in ("Claim", "Appeal"):
        body.update(
            authorization=s.get("approval"),
            charge=s["charge"],
            performed=s["service_proof"],
        )
    if stage == "Appeal":
        body.update(
            original=s["adjudication"],
            reason=s["reason"],
            expected=s["allowed"],
            disputed=s["gap"],
            deadline=s["deadline"],
            request="Review contracted allowed amount and attached evidence",
        )
    if stage == "Collection":
        body.update(
            consent=s["collection_consent"],
            installment=s["index"],
            amount=s["plan"][s["index"]],
        )
    if stage == "Writeback":
        body.update(
            payer_cash=s["paid"],
            patient_cash=s.get("collected", 0),
            unresolved=s["gap"],
            adjudication=s["adjudication"],
        )
    return dict(
        kind=stage,
        body=body,
        key=digest([s.get("namespace"), stage, body, s["receipts"]]),
    )


def review(s, action, data, actor, now):
    require(actor != s["owner"] and ref(data["ticket"]))
    stage = s["state"]
    if action == "return":
        require(
            stage in ("Clinical review", "Appeal review", "Plan review", "Claim review")
        )
        s.update(state="Held", hold=data["ticket"])
        return
    require(action == "approve")
    if stage == "Clinical review":
        require(day(now) <= day(s["deadline"]) and data["verified"] is True)
        s.update(
            review=data["ticket"],
            state="Authorization" if s["requires_auth"] else "Claim review",
        )
    elif stage == "Claim review":
        require(
            day(s["service"]) <= day(now) <= day(s["deadline"])
            and data["performed"] is True
        )
        s.update(state="Claim", service_proof=ref(data["ticket"]))
    elif stage == "Appeal review":
        require(day(now) <= day(s["deadline"]) and s["gap"] > 0)
        s.update(state="Appeal", review=data["ticket"])
    elif stage == "Plan review":
        require(s["responsibility"] > 0 and data["agreed"] is True)
        plan = estimate(
            s["responsibility"],
            s["responsibility"],
            0,
            0,
            s["responsibility"],
            data["months"],
        )
        s.update(
            state="Collection",
            collection_consent=ref(data["consent"]),
            plan=plan["installments"],
            index=0,
            collected=0,
            next_due=now,
        )
    else:
        raise ValueError("No review pending")
    s["reviewer"] = actor


def settle(s):
    s["state"] = "Plan review" if s["responsibility"] else "Writeback"


def receive(s, r, book, model, now):
    stage = s["state"]
    proof = ref(r["receipt"])
    require(proof not in s["receipts"] and r["key"] == outbound(s)["key"])
    status = r["status"]
    if status == "Pending":
        s["tracking"] = proof
        return
    if status == "Rejected":
        s.update(state="Held", hold=ref(r["reason"]))
    elif stage in ("Eligibility", "Call"):
        if status == "Unavailable" and stage == "Eligibility" and s["phone_consent"]:
            s["state"] = "Call"
        else:
            require(status == "Verified" and type(r["active"]) is bool)
            mismatch = not r["active"] or number(r["remaining_units"]) < s["units"]
            s["features"] = dict(
                authorization_missing=s["requires_auth"],
                documentation_missing=bool(s["documents"]),
                eligibility_mismatch=mismatch,
            )
            if model:
                s["risk"] = denial_model.predict(
                    model, s["payer"], s["specialty"], s["features"]
                )
            s["estimate"] = estimate(
                s["allowed"],
                r["deductible"],
                r["coinsurance_bps"],
                r["copay"],
                r["oop_remaining"],
                r["months"],
            )
            if mismatch:
                s.update(state="Held", hold="Coverage")
            elif s["documents"]:
                s.update(state="Chart")
            else:
                s.update(state="Clinical review", evidence={})
    elif stage == "Chart":
        require(
            status == "Retrieved"
            and set(r["evidence"]) == set(s["documents"])
            and r["member"] == s["member"]
        )
        s.update(
            evidence={k: ref(v) for k, v in r["evidence"].items()},
            state="Clinical review",
        )
    elif stage == "Authorization":
        require(status == "Approved")
        if (
            day(r["from"]) <= day(s["service"]) <= day(r["through"])
            and number(r["units"]) >= s["units"]
        ):
            s.update(state="Claim review", approval=ref(r["approval"]))
        else:
            s.update(state="Held", hold="Authorization limits")
    elif stage in ("Claim", "Appeal"):
        require(status == "Adjudicated")
        cash = number(r["cumulative_paid"])
        require(
            number(r["matched_deposits"]) == cash
            and (cash == 0 or ref(r["bank_reference"]))
        )
        liability = number(r["responsibility"])
        other = number(r["other"])
        old = s["paid"]
        s.update(
            paid=cash,
            responsibility=liability,
            other=other,
            adjudication=proof,
            reason=ref(r["reason"]),
        )
        if stage == "Appeal":
            s["recovered"] = cash - old
        s["gap"] = price(s, book)["gap"]
        if cash + liability + other > s["allowed"] or cash < old:
            s.update(state="Held", hold="Balance review")
        elif s["gap"] and stage == "Claim":
            s["state"] = "Appeal review"
        elif s["gap"]:
            s.update(state="Held", hold="Residual balance")
        else:
            settle(s)
    elif stage == "Collection":
        require(
            status == "Settled"
            and now >= s["next_due"]
            and number(r["amount"]) == s["plan"][s["index"]]
        )
        s["collected"] += r["amount"]
        s["index"] += 1
        if s["index"] == len(s["plan"]):
            require(s["collected"] == s["responsibility"])
            s["state"] = "Writeback"
        else:
            s["next_due"] = str(day(now) + timedelta(days=30))
    elif stage == "Writeback":
        require(status == "Recorded" and r["task"] == outbound(s)["body"]["task"]["id"])
        s["state"] = "Closed"
    else:
        raise ValueError("Unknown transition")
    s["receipts"].append(proof)
    s.pop("tracking", None)
