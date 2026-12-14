"""Human review only. Never alters clinical, coverage, filing, or money systems."""

from collections import Counter, defaultdict
import datetime as dt, json, re, csv
from common import require, find, text, uid
from cms_v28 import digest
from revenue_portfolio import ref, day, number
import transitions, ehr_network


def flag(x):
    require(type(x) == bool)
    return x


def rows(p):
    data = p["rows"]
    require(type(data) == list and 0 < len(data) <= 1000)
    require(len({ref(x["id"]) for x in data}) == len(data), "Duplicate row")
    return data


def risk(p):
    require(p["payment_year"] == 2027)
    encounters = {ref(e["id"]): e for e in p["encounters"]}
    require(len(encounters) == len(p["encounters"]))
    output = Counter()
    for x in rows(p):
        member = ref(x["member"])
        source = x["source"]
        require(source in ("encounter", "chart"))
        e = encounters.get(x["encounter"])
        if x["encounter"] is None and source == "chart":
            result = (
                "Review switch exception"
                if flag(x["switched"])
                else "Unlinked chart review"
            )
        elif not e or e["member"] != member or day(e["service"]) != day(x["service"]):
            result = "Missing or mismatched encounter"
        elif e["mode"] == "audio":
            result = "Audio only"
        elif e["mode"] not in ("in-person", "video"):
            result = "Unknown modality"
        elif not flag(x["documented"]):
            result = "Documentation missing"
        else:
            result = "Linked for reviewer"
        output[result] += 1
    return dict(
        outcomes=dict(output), review=len(p["rows"]) - output["Linked for reviewer"]
    )


def instant(v):
    t = dt.datetime.fromisoformat(v)
    require(t.tzinfo is not None)
    return t.astimezone(dt.timezone.utc)


def authorization(p):
    """Preflight only. The payer supplies the applicable earlier deadline, including local calendar rules."""
    bundle = p["bundle"]
    require(
        bundle["resourceType"] == "Bundle"
        and bundle["type"] == "collection"
        and p["scope"] == "non-drug"
        and p["applicable"] is True
    )
    resources = [e["resource"] for e in bundle["entry"]]
    claim = resources[0]
    require(
        claim["resourceType"] == "Claim"
        and claim["use"] == "preauthorization"
        and claim["status"] == "active"
    )
    lookup = {x["resourceType"] + "/" + ref(x["id"]): x for x in resources}
    require(
        len(lookup) == len(resources)
        and sum(r["resourceType"] == "Claim" for r in resources) == 1
    )
    patient = claim["patient"]["reference"]
    require(lookup[patient]["resourceType"] == "Patient")
    coverage = lookup[claim["insurance"][0]["coverage"]["reference"]]
    require(
        coverage["resourceType"] == "Coverage"
        and coverage["beneficiary"]["reference"] == patient
    )
    require(
        claim["item"] and all(i["productOrService"]["coding"] for i in claim["item"])
    )
    received = instant(p["received"])
    asof = instant(p["as_of"])
    require(asof >= received and p["priority"] in ("expedited", "standard"))
    due = min(
        instant(p["deadline"]),
        received + dt.timedelta(hours=72 if p["priority"] == "expedited" else 168),
    )
    require(due >= received)
    response = p.get("response")
    state = "Pending"
    clock = asof
    if response is not None:
        require(
            response["resourceType"] == "ClaimResponse"
            and response["request"]["reference"] == "Claim/" + claim["id"]
            and response["patient"]["reference"] == patient
            and response["use"] == "preauthorization"
            and response["status"] == "active"
        )
        if response["outcome"] == "complete":
            state = p["decision"]
            require(state in ("Approved", "Denied"))
            clock = instant(p["decision_at"])
            require(received <= clock <= asof)
            if state == "Denied":
                require(
                    response.get("disposition", "").strip()
                    and p["reason_verified"] is True,
                    "Review the specific denial reason",
                )
        else:
            require(response["outcome"] in ("queued", "partial", "error"))
    return dict(
        deadline=due.isoformat(),
        decision=state,
        overdue=clock > due,
        remaining_minutes=int((due - clock).total_seconds() // 60),
        sent=False,
    )


def eligibility(p):
    now = day(p["as_of"])
    due = now + dt.timedelta(days=30)
    counts = Counter()
    require(re.fullmatch("[A-Z]{2}", p["state"]))
    for x in rows(p):
        status = x["status"]
        require(status in ("active", "inactive", "unknown"))
        if status != "active" or not x.get("verified") or not x.get("through"):
            reason = "Verify coverage with state"
        elif not (day(x["verified"]) <= now <= day(x["through"])) or (
            now - day(x["verified"])
        ).days > number(p["max_age"], 0, 365):
            reason = "Refresh state evidence"
        elif day(x["through"]) <= due:
            reason = "Renewal approaching"
        elif flag(x["requires_review"]) and not flag(x["exception_checked"]):
            reason = "Check state exemptions"
        else:
            reason = "Monitor"
        counts[reason] += 1
    return dict(queue=dict(counts), eligibility_decision=False)


def integrity(p):
    # Reversals must explicitly reference an earlier posting and preserve line identity.
    amounts = Counter()
    allowed = {}
    history = {}
    seen = set()
    duplicates = 0
    for x in rows(p):
        key = (ref(x["payer"]), ref(x["line"]))
        amount = number(x["cents"], 1)
        limit = number(x["expected"])
        require(allowed.setdefault(key, limit) == limit)
        if x.get("reverses"):
            original = history.pop(x["reverses"], None)
            require(original == (key, amount), "Unmatched or repeated reversal")
            amounts[key] -= amount
        else:
            fingerprint = (key, ref(x["remit"]), amount)
            duplicates += int(fingerprint in seen)
            seen.add(fingerprint)
            history[x["id"]] = (key, amount)
            amounts[key] += amount
    delta = [amounts[k] - v for k, v in allowed.items()]
    return dict(
        net_cents=sum(amounts.values()),
        possible_duplicates=duplicates,
        above_expected_cents=sum(max(v, 0) for v in delta),
        below_expected_cents=sum(max(-v, 0) for v in delta),
        posted=False,
    )


def governance(p):
    require(re.fullmatch("[a-f0-9]{64}", p["model"]))
    groups = defaultdict(Counter)
    for x in rows(p):
        g = groups[ref(x["group"])]
        truth = flag(x["actual"])
        g["n"] += 1
        for model in ("baseline", "candidate"):
            pred = number(x[model], 0, 10000)
            g[model] += (pred - 10000 * truth) ** 2
            g[model + "_miss"] += int(truth and pred < 5000)
    require(len(groups) <= 25)
    holds = Counter()
    for g in groups.values():
        if g["n"] < 50:
            holds["Small subgroup"] += 1
        if g["candidate"] > g["baseline"]:
            holds["Calibration loss increased"] += 1
        if g["candidate_miss"] > g["baseline_miss"]:
            holds["Missed positives increased"] += 1
    n = len(p["rows"])
    return dict(
        model=p["model"],
        subgroups=len(groups),
        holds=dict(holds),
        brier={
            k: sum(g[k] for g in groups.values()) / n / 100000000
            for k in ("candidate", "baseline")
        },
        deploy=False,
    )


def budget(p):
    elapsed = number(p["elapsed_months"], 1, 12)
    total = number(p["annual_cents"], 1)
    data = rows(p)
    require(
        sum(number(x["allocation"]) for x in data) == total,
        "Allocations must match appropriation",
    )
    forecast = [
        (number(x["spent"]) * 12 + elapsed - 1) // elapsed
        + number(x["future_commitments"])
        for x in data
    ]
    return dict(
        appropriation=total,
        projected_cents=sum(forecast),
        headroom_cents=total - sum(forecast),
        units_over=sum(f > x["allocation"] for f, x in zip(forecast, data)),
        payment_authority=False,
    )


def public(p):
    # Aggregated program counts only.
    out = Counter()
    for x in rows(p):
        require(
            set(x)
            == {
                "id",
                "opening",
                "received",
                "resolved",
                "closing",
                "overdue",
                "paid_cents",
            }
        )
        for k in set(x) - {"id"}:
            out[k] += number(x[k])
        require(
            x["opening"] + x["received"] == x["resolved"] + x["closing"]
            and x["overdue"] <= x["closing"],
            "Unbalanced program queue",
        )
    return dict(
        totals=dict(out),
        overdue_bps=(
            10000 * out["overdue"] // out["closing"] if out["closing"] else None
        ),
    )


def partner(p):
    require(re.fullmatch("#[A-Fa-f0-9]{6}", p["accent"]))
    require(re.fullmatch("[A-Za-z0-9 .-]{1,45}", p["brand"]) and p["brand"].strip())
    require(day(p["until"]) > day(p["start"]))
    n = number(p["seats"], 1, 50000)
    return dict(
        brand=p["brand"],
        accent=p["accent"],
        start=p["start"],
        until=p["until"],
        monthly_cents=n * number(p["seat_cents"], 1, 10000000),
        seat_limit=n,
    )


def study(p):
    import payer_study

    labels = payer_study.LABELS["Risk"]
    require(type(p["reviewers"]) == list)
    require(len(set(ref(x) for x in p["reviewers"])) == len(p["reviewers"]) == 3)
    data = rows(p)
    s = dict(
        scope=dict(product="Risk", thresholds=payer_study.THRESHOLDS),
        reviews={},
        resolutions={},
    )
    for x in data:
        a, b = x["first"], x["second"]
        require(a in labels + ["Uncertain"] and b in labels + ["Uncertain"])
        require(x["incumbent"] in labels and x["assisted"] in labels)
        s["reviews"][x["id"]] = {"reader1": {"label": a}, "reader2": {"label": b}}
        if a != b:
            choice = x.get("adjudicated", "Uncertain")
            require(choice in labels + ["Uncertain"])
            s["resolutions"][x["id"]] = {"label": choice}
    result = {}
    for key in ("incumbent", "assisted"):
        s["values"] = {x["id"]: x[key] for x in data}
        result[key] = payer_study.metrics(s)
    result["minutes_difference"] = number(p["baseline_minutes"]) - number(
        p["assisted_minutes"]
    )
    result["authority"] = (
        "Offline comparison only. Verify source and independent reviewers in IQ."
    )
    return result


ENGINES = {
    "Encounter": risk,
    "Authorization": authorization,
    "Audit": study,
    "Migration": transitions.compare,
    "Medicaid": eligibility,
    "Integrity": integrity,
    "Governance": governance,
    "Budget": budget,
    "Agency": public,
    "Partner": partner,
}
ACTIONS = {"review_run", "review_verify", "review_revoke", "review_probe"}


def apply(s, op, p, actor, t):
    records = s.setdefault("review_runs", [])
    if op in ("review_revoke", "review_verify"):
        item = find(records, p)
        ticket = ref(text(p, "ticket", 64))
        require(item["status"] != "Withdrawn")
        if op == "review_verify":
            require(
                item["actor"] != actor and item["status"] == "Pending",
                "A different administrator must verify",
            )
            if item["kind"] == "Partner":
                require(item["result"]["start"] <= str(t) < item["result"]["until"])
                require(
                    not any(
                        r["kind"] == "Partner"
                        and r["status"] == "Reviewed"
                        and r["result"]["until"] > str(t)
                        for r in records
                    ),
                    "Withdraw the current brand first",
                )
            item.update(
                status="Reviewed", reviewer=actor, verified=str(t), reference=ticket
            )
        else:
            item.update(
                status="Withdrawn", withdrawn_by=actor, withdrawn=str(t), reason=ticket
            )
        return item["id"]
    require(len(records) < 500)
    if op == "review_probe":
        kind = "FHIR"
        result = dict(p["_external"], reference=ref(text(p, "reference", 64)))
        key = digest([kind, result, str(t)])
    else:
        kind = text(p, "kind")
        require(kind in ENGINES)
        try:
            packet = json.loads(text(p, "packet", 800000))
            result = ENGINES[kind](packet)
            key = digest([kind, packet])
        except (
            csv.Error,
            RecursionError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            OverflowError,
            AttributeError,
        ):
            raise ValueError(
                "Review held. Check the packet against the example, identities, dates and control totals."
            ) from None
    require(
        not any(x["checksum"] == key and x["status"] != "Withdrawn" for x in records),
        "Already assessed",
    )
    records.insert(
        0,
        dict(
            id=uid(),
            actor=actor,
            day=str(t),
            kind=kind,
            status="Pending",
            result=result,
            checksum=key,
            production_approved=False,
        ),
    )
    return records[0]["id"]


def active_brand(s, t):
    return next(
        (
            x["result"]
            for x in s.get("review_runs", [])
            if x["status"] == "Reviewed"
            and x["kind"] == "Partner"
            and x["result"]["start"] <= str(t) < x["result"]["until"]
        ),
        None,
    )


PRODUCTS = {
    "Encounter": "Risk",
    "Authorization": "Revenue",
    "Audit": "Risk",
    "Migration": "Revenue",
    "Medicaid": "Revenue",
    "Integrity": "Integrity",
    "Governance": "Integrity",
    "Budget": "Revenue",
    "Agency": "Revenue",
    "Partner": "Revenue",
    "FHIR": "Revenue",
}


def visible(s, enabled):
    return [x for x in s.get("review_runs", []) if PRODUCTS[x["kind"]] in enabled]


def permitted(s, op, p, enabled):
    if op == "review_run":
        kind = p.get("kind")
    elif op == "review_probe":
        kind = "FHIR"
    else:
        kind = find(s.get("review_runs", []), p)["kind"]
    return PRODUCTS.get(kind) in enabled
