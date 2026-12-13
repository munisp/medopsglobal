from common import *
from specialties import specialty
import payer

slug = "medops-global"
admin = [
    "approve",
    "payment",
    "close",
    "allocate",
    "reverse",
    "dispatch",
    "inquiry",
    "recheck",
    "resolve",
    "cancel",
]


def blank():
    return {"items": []}


def seed(t):
    s = blank()
    for i, (payer, val, reason) in enumerate(
        [
            ("Summit Health", 4200, "Authorization"),
            ("Union Mutual", 1650, "Underpayment"),
            ("Orchard Plan", 795, "Eligibility"),
            ("River PPO", 3100, "Documentation"),
        ]
    ):
        apply(
            s,
            "new",
            dict(
                name="PT-10" + str(i),
                payer=payer,
                amount=str(val),
                reason=reason,
                due=str(t + dt.timedelta(days=[2, 12, 6, 21][i])),
                owner=["Ari", "Dee"][i % 2],
            ),
            t,
        )
    apply(
        s,
        "prepare",
        dict(
            id=s["items"][1]["id"], proof="Synthetic remittance A3, contract schedule 2"
        ),
        t,
    )
    return s


steps = {
    "Authorization": "Match approved dates, service codes and remaining visits to the authorization letter.",
    "Underpayment": "Reconcile allowed amount against the contract schedule and prior remittance.",
    "Eligibility": "Verify member coverage on the service date and coordination of benefits.",
    "Documentation": "Confirm the payer checklist and obtain the signed records through approved channels.",
}


def tick(s, t):
    changed = False
    for r in s["items"]:
        flag = (
            r["state"] != "Closed" and (dt.date.fromisoformat(r["due"]) - t).days <= 3
        )
        if r.get("flag") != flag:
            r["flag"] = flag
            changed = True
    return changed


def apply(s, a, p, t):
    if a == "remit":
        from remittance import compare

        s["remittance"] = compare(s, text(p, "edi", 1900000))
        return
    if a == "fhir":
        import json

        e = json.loads(text(p, "resource", 100000))
        require(
            isinstance(e, dict) and e.get("resourceType") == "ExplanationOfBenefit",
            "Expected a synthetic ExplanationOfBenefit",
        )
        require(e.get("status") == "active", "Check EOB status")
        apply(
            s,
            "new",
            dict(p, name=text(e, "id"), payer=text(e["insurer"], "display")),
            t,
        )
        provider = e.get("provider")
        if isinstance(provider, dict) and provider.get("reference"):
            from cms_v28 import digest

            s["items"][-1]["provider"] = digest(text(provider, "reference"))
        s["items"][-1]["notes"].append(
            "EOB source " + e["id"] + " • amount and deadline entered by analyst"
        )
        return
    if a == "new":
        name = text(p, "name")
        reason = text(p, "reason")
        require(reason in steps)
        require(
            not any(r["name"] == name for r in s["items"]), "Duplicate claim reference"
        )
        s["items"].append(
            dict(
                id=uid(),
                name=name,
                opened=str(t),
                payer=text(p, "payer"),
                specialty=specialty(p.get("specialty", "Unclassified")),
                amount=cents(p, "amount"),
                paid=0,
                reason=reason,
                due=str(date(p, "due")),
                owner=text(p, "owner"),
                state="Investigate",
                receipts=[],
                notes=[],
            )
        )
    else:
        r = find(s["items"], p)
        require(not payer.pending(r), "Reconcile the pending payer request first")
        state = r["state"]
        if a == "triage" and state == "Investigate":
            from intelligence import suggest

            r["note"] = text(p, "note", 2000)
            r["suggestion"] = suggest(r["note"], s["items"])
        elif a == "confirm" and state == "Investigate" and "note" in r:
            require(p["reason"] in steps)
            r.update(verified_note=r["note"], reason=p["reason"])
        elif a == "prepare" and state in ["Investigate", "Review"]:
            r.pop("team", None)
            r["proof"] = text(p, "proof", 3000)
            r["state"] = "Review"
        elif a == "approve" and state == "Review":
            require(
                r["due"] >= str(t),
                "Expired deadline. Verify exception with payer first.",
            )
            r["state"] = "Approved"
        elif a == "file" and state == "Approved":
            require(r["due"] >= str(t), "Verify the filing deadline before filing")
            r["confirmation"] = text(p, "confirmation")
            r["state"] = "Filed"
        elif a == "allocate" and state != "Closed":
            from remittance import allocate

            data, line = allocate(s, r, p)
            apply(s, "payment", data, t)
            if line.get("allocation_group"):
                r["postings"][-1]["trace"] = line["allocation_group"]
            line["review"] = "recorded"
            return
        elif a == "reverse":
            ref = text(p, "ref")
            item = next(
                (
                    x
                    for x in r.get("postings", [])
                    if x["ref"] == ref and not x.get("reversed")
                ),
                None,
            )
            require(item and r["paid"] >= item["cents"], "Select an unreversed posting")
            item.update(reversed=str(t), reason=text(p, "reason"))
            r["paid"] -= item["cents"]
            r["state"] = "Filed" if r.get("confirmation") else "Investigate"
            r["notes"].append("Reversed " + ref + " • " + item["reason"])
        elif a == "payment" and state != "Closed":
            v = cents(p, "amount")
            ref = text(p, "ref")
            require(
                not any(ref in x["receipts"] for x in s["items"]),
                "Duplicate payment reference",
            )
            require(v <= r["amount"] - r["paid"], "Exceeds remaining balance")
            r["receipts"].append(ref)
            r.setdefault("postings", []).append(dict(ref=ref, cents=v, day=str(t)))
            r["paid"] += v
            if state == "Approved":
                r["state"] = "Review"
            if r["paid"] == r["amount"]:
                r["state"] = "Closed"
        elif a == "close" and state != "Closed":
            r["notes"].append(text(p, "reason"))
            r["state"] = "Closed"
        elif a == "note" and state != "Closed":
            r["notes"].append(text(p, "note"))
            r["due"] = str(date(p, "due"))
            r["owner"] = text(p, "owner")
            if state == "Approved":
                r["state"] = "Review"
        else:
            raise ValueError("Invalid claim transition")
    tick(s, t)


def view(s, t, connected=False):
    rows = []
    active = [r for r in s["items"] if r["state"] != "Closed"]
    for r in s["items"]:
        days = (dt.date.fromisoformat(r["due"]) - t).days
        left = r["amount"] - r["paid"]
        # Mirror engine.rs in the bulk view without spawning a process per claim.
        score = min(left // 10000, 40) + max(0, min(60, 60 - days * 5))
        actions = {
            "Investigate": ["prepare", "triage"] + (["confirm"] if "note" in r else []),
            "Review": ["approve", "prepare"],
            "Approved": ["file"],
            "Filed": [],
            "Closed": [],
        }[r["state"]]
        if r["state"] != "Closed":
            actions += ["payment", "note", "close"]
        if any(not x.get("reversed") for x in r.get("postings", [])):
            actions.append("reverse")
        if r["state"] != "Closed" and any(
            x["claim"] == r["name"]
            and x.get("receipt")
            and x["review"] == "verify payment allocation"
            for x in s.get("remittance", [])
        ):
            actions.append("allocate")
        if connected and r["state"] == "Investigate":
            actions.append("inquiry")
        if connected and r["state"] == "Approved":
            actions.append("dispatch")
        if payer.pending(r):
            actions = {"queued": ["cancel"], "review": ["recheck", "resolve"]}.get(
                r["requests"][-1]["state"], []
            )
        draft = f"To {r['payer']} | Request for reconsideration\nClaim {r['name']} • {r['reason']}\nPlease review the outstanding {money(left)} against the following evidence.\n{r.get('proof','[Evidence required]')}\nPlease provide a revised determination or an itemized explanation.\nInternal review required before transmission."
        rows.append(
            dict(
                id=r["id"],
                title=r["name"],
                subtitle=r["payer"]
                + " · "
                + r["reason"]
                + " · "
                + r.get("specialty", "Unclassified"),
                status=r["state"],
                value=money(left),
                meta=r["owner"] + " · " + r["due"],
                score=score if actions else -1,
                urgent=r["flag"],
                actions=actions,
                detail=r.get("suggestion", "")
                + "\n"
                + steps[r["reason"]]
                + "".join(
                    "\nPartner "
                    + x["kind"]
                    + " • "
                    + x["state"]
                    + " • "
                    + x.get("receipt", x["id"])
                    for x in r.get("requests", [])
                )
                + "\nRecovered "
                + money(r["paid"])
                + " • "
                + r.get("confirmation", "No filing confirmation")
                + "\n"
                + "\n".join(r["notes"])
                + "".join(
                    "\n"
                    + x["ref"]
                    + " • "
                    + money(x["cents"])
                    + (" reversed" if x.get("reversed") else "")
                    for x in r.get("postings", [])
                ),
                report=draft,
            )
        )
    return dict(
        remittance=s.get("remittance", []),
        metrics=metrics(s, active),
        rows=sorted(rows, key=lambda r: -r["score"]),
    )


def metrics(s, active):
    return [
        ["Open claims", len(active)],
        ["Outstanding", money(sum(r["amount"] - r["paid"] for r in active))],
        ["Due ≤ 3 days", sum(r["flag"] for r in active)],
        ["Recovered", money(sum(r["paid"] for r in s["items"]))],
    ]
