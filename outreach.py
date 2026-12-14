"""Operator-managed business pipeline. This module never delivers messages."""

import datetime as dt
from common import text, require, find, uid, date

ACTIONS = {"lead_add", "lead_step"}
TRACKS = ("Practice", "Billing partner", "Health plan", "Advisor")
STAGES = (
    "Research",
    "Contacted",
    "Discovery",
    "Scoped",
    "Agreement",
    "Pilot",
    "Evaluation",
    "Renewed",
)
STOPS = ("Closed", "Do not contact")
SUBJECT = {
    "Practice": "Compare one payer’s authorization denials",
    "Billing partner": "A shared review of one backlog",
    "Health plan": "Test chart evidence and coding quality",
    "Advisor": "Design a rehabilitation billing pilot",
}
PITCH = {
    "Practice": "Could we compare preparation time and net receipts for one payer product alongside your current biller? Your team keeps filing authority.",
    "Billing partner": "Would you evaluate a jointly reviewed denial queue? You retain client ownership and filing responsibility. We would agree on duplicate prevention and reconciliation first.",
    "Health plan": "Could we walk through a fictional 2027 risk adjustment sample in 20 minutes? Your team can compare both directions of disagreement before choosing an independent reviewer. Please send no member information.",
    "Advisor": "Would you consider advising a paid 90-day pilot on specialty coding, payer operations and practice onboarding?",
}


def apply(s, op, p, actor, t):
    leads = s.setdefault("leads", [])
    if op not in ("lead_add", "lead_step"):
        return business(s, op, p, actor, t)
    if op == "lead_add":
        company = text(p, "company", 90)
        require(
            not any(
                " ".join(r["company"].casefold().split())
                == " ".join(company.casefold().split())
                for r in leads
            ),
            "Account already exists",
        )
        require(
            canonical(company)
            and len(leads) < 2000
            and all(canonical(company) != canonical(x["company"]) for x in leads)
        )
        track = text(p, "track")
        require(track in TRACKS)
        leads.append(
            dict(
                id=uid(),
                company=company,
                owner=text(p, "owner"),
                track=track,
                stage="Research",
                due=str(t),
                history=[],
            )
        )
    else:
        r = find(leads, p)
        result = text(p, "stage")
        require(r["stage"] not in STOPS)
        i = STAGES.index(r["stage"])
        require(
            result in STOPS or result in STAGES[i : i + 2],
            "Progress one stage at a time",
        )
        if result in ("Agreement", "Pilot", "Evaluation", "Renewed"):
            require(r.get("deal"), "Enter an opportunity before contracting")
        if result in ("Pilot", "Evaluation", "Renewed"):
            require(not missing(r, t), "Independent onboarding checks required")
        if result not in STOPS:
            require(date(p, "due") >= t)
            r["due"] = str(date(p, "due"))
        else:
            r["due"] = None
        r.update(stage=result)
        r["history"].append(
            dict(stage=result, actor=actor, day=str(t), ticket=text(p, "ticket"))
        )


def dashboard(s, t):
    return [
        dict(
            r,
            pending=missing(r, t),
            due_now=bool(r["due"] and r["due"] <= str(t)),
            draft=(
                ""
                if r["stage"] in STOPS
                else SUBJECT[r["track"]]
                + "\n\n"
                + PITCH[r["track"]]
                + " Could we schedule 25 minutes with a synthetic example? Please keep patient details out of email."
            ),
        )
        for r in s.get("leads", [])
    ]


# Business records only. No external communication or patient workspace activation.
import json, re, unicodedata
from common import cents
from cms_v28 import digest

CHECKS = ("Contract", "Privacy", "Identity", "Integration", "Recovery", "Acceptance")
ACTIONS.update({"lead_import", "lead_deal", "lead_check", "lead_verify", "lead_demo"})


def canonical(value):
    return "".join(
        c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum()
    )


def qualify(row):
    require(
        set(row)
        == {"company", "track", "state", "locations", "need", "buyer", "source"}
    )
    require(all(type(row[k]) == str for k in ("state", "source", "company", "track")))
    company = text(row, "company", 90)
    require(
        canonical(company)
        and row["track"] in TRACKS
        and re.fullmatch("[A-Z]{2}", row["state"])
    )
    require(
        type(row["locations"]) == int
        and 0 <= row["locations"] <= 100000
        and type(row["need"]) == type(row["buyer"]) == bool
    )
    require(re.fullmatch("[a-zA-Z0-9._-]{1,80}", row["source"]))
    return (
        20 * (row["state"] in ("MD", "VA", "DC"))
        + 20 * (row["track"] in ("Practice", "Health plan"))
        + 10 * (row["locations"] >= 5)
        + 30 * row["need"]
        + 20 * row["buyer"]
    )


def missing(row, t):
    last = {x["step"]: x for x in row.get("evidence", [])}
    return [
        k
        for k in CHECKS
        if not last.get(k, {}).get("reviewer") or last[k]["expires"] <= str(t)
    ]


def demo(track):
    from lab_config import parameters, PRESETS
    from lab_market import simulate

    result = {
        "synthetic": True,
        "release": False,
        "focus": "Quality review" if track == "Health plan" else "Preventable denials",
    }
    for label in ("Baseline", "Eligibility screening"):
        m, r, _ = simulate(parameters(dict(PRESETS[label], size="Preview", seed=73)))
        result[label] = dict(
            members=m["members"],
            claims=m["claims"],
            preventable=r["preventable"],
            denied=r["denied"],
            paid_cents=r["paid_cents"],
        )
    if track == "Health plan":
        from pathlib import Path
        import payer_prepare

        training = json.loads(
            Path(__file__)
            .with_name("web")
            .joinpath("review-examples.json")
            .read_bytes()
        )
        result["sample_measures"] = payer_prepare.prepare(
            training["rq_import"]["document"]
        )["summary"]["measures"]
    return result


def business(s, op, p, actor, t):
    leads = s.setdefault("leads", [])
    if op == "lead_import":
        try:
            rows = json.loads(text(p, "packet", 250000))
        except RecursionError:
            raise ValueError("Invalid prospect batch")
        require(isinstance(rows, list) and 0 < len(rows) <= 250)
        owner = text(p, "owner", 60)
        names = {canonical(x["company"]) for x in leads}
        sources = {x["profile"]["source"] for x in leads if x.get("profile")}
        new = []
        for row in rows:
            require(type(row) == dict)
            score = qualify(row)
            key = canonical(row["company"])
            if key in names or row["source"] in sources:
                continue
            names.add(key)
            sources.add(row["source"])
            new.append(
                dict(
                    company=row["company"].strip(),
                    track=row["track"],
                    id=uid(),
                    profile=row,
                    score=score,
                    owner=owner,
                    stage="Research",
                    due=str(t + dt.timedelta(days=0 if score >= 70 else 7)),
                    history=[],
                )
            )
        require(len(leads) + len(new) <= 2000)
        leads.extend(new)
        s["last_import"] = dict(
            added=len(new), duplicates=len(rows) - len(new), day=str(t)
        )
        return
    row = find(leads, p)
    require(row["stage"] not in STOPS)
    if op == "lead_demo":
        row["demo"] = demo(row["track"])
        row["history"].append(dict(actor=actor, day=str(t), demo=digest(row["demo"])))
        return
    ref = text(p, "ticket", 80)
    require(re.fullmatch("[a-zA-Z0-9_.-]+", ref))
    if op == "lead_deal":
        require(row["stage"] not in ("Agreement", "Pilot", "Evaluation", "Renewed"))
        close = date(p, "close")
        value = cents(p, "monthly")
        require(close >= t and value <= 100000000)
        row["deal"] = dict(monthly=value, close=str(close), ticket=ref)
        row["history"].append(dict(actor=actor, day=str(t), deal=dict(row["deal"])))
        return
    step = text(p, "step")
    require(step in CHECKS and row.get("deal"))
    records = row.setdefault("evidence", [])
    if op == "lead_check":
        require(date(p, "expires") > t)
        records.append(
            dict(step=step, actor=actor, day=str(t), expires=p["expires"], ref=ref)
        )
    else:
        require(op == "lead_verify")
        item = next((e for e in reversed(records) if e["step"] == step), None)
        require(
            item
            and item["actor"] != actor
            and not item.get("reviewer")
            and item["expires"] > str(t)
            and item["ref"] == ref
        )
        item.update(reviewer=actor, verified=str(t))


def design_partners(active, t):
    return {
        track: dict(
            target=target,
            active=len(
                {
                    canonical(x["company"])
                    for x in active
                    if x["track"] == track
                    and x["stage"] in ("Pilot", "Evaluation", "Renewed")
                    and x.get("deal")
                    and not missing(x, t)
                    and x.get("profile", {}).get("source", "").startswith("Design27.")
                }
            ),
        )
        for track, target in [("Health plan", 2), ("Practice", 3)]
    }


def executive(s, t, supervisor, cert):
    import practice

    data = practice.dashboard(s, t)
    active = [x for x in s.get("leads", []) if x["stage"] not in STOPS]
    pipeline = [
        x["deal"]
        for x in active
        if x.get("deal")
        and x["stage"] not in ("Renewed", "Agreement", "Pilot", "Evaluation")
    ]
    return dict(
        partners=design_partners(active, t),
        last_import=s.get("last_import"),
        qualified=sum(x.get("score", 0) >= 70 for x in active),
        open_monthly=sum(d["monthly"] for d in pipeline),
        overdue=sum(d["close"] < str(t) for d in pipeline),
        onboarding_holds=sum(
            bool(missing(x, t))
            for x in active
            if x["stage"] in ("Agreement", "Pilot", "Evaluation", "Renewed")
        ),
        finance=next(iter(data.get("periods", [])), None),
        mode=supervisor["effective"],
        issues=supervisor["issues"],
        checks=supervisor["checks"],
        payer=cert["issue"] or "Verified",
        practice_missing=data.get("missing", list(practice.STEPS)),
    )


def intake(s, tenant, t):
    """One signed queue head on each scheduler pass. No calls to prospect systems."""
    import os, base64
    from pathlib import Path
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if os.getenv("MEDOPS_COMPANY_TENANT") != tenant or not os.getenv(
        "MEDOPS_PROSPECT_FEED"
    ):
        return False
    path = Path(os.environ["MEDOPS_PROSPECT_FEED"])
    require(path.stat().st_size <= 500000)
    envelope = json.loads(path.read_bytes())
    raw = base64.b64decode(envelope["payload"], validate=True)
    Ed25519PublicKey.from_public_bytes(
        base64.b64decode(os.environ["MEDOPS_PROSPECT_KEY"], validate=True)
    ).verify(base64.b64decode(envelope["signature"], validate=True), raw)
    doc = json.loads(raw)
    require(
        doc["tenant"] == tenant
        and doc["kind"] == "organization-feed-v1"
        and type(doc["sequence"]) == int
    )
    previous = s.get("prospect_cursor", {})
    if previous.get("digest") == digest(doc):
        return False
    require(
        doc["sequence"] == previous.get("sequence", 0) + 1
        and date(doc, "issued")
        <= t
        < date(doc, "expires")
        <= date(doc, "issued") + dt.timedelta(days=7)
    )
    business(
        s,
        "lead_import",
        dict(owner=doc["owner"], packet=json.dumps(doc["rows"])),
        "scheduler",
        t,
    )
    s["prospect_cursor"] = dict(sequence=doc["sequence"], digest=digest(doc))
    return True
