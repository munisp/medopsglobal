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
    "Health plan": "Could we compare evidence retrieval, unsupported coding findings and reviewer agreement against an independently reviewed sample?",
    "Advisor": "Would you consider advising a paid 90-day pilot on specialty coding, payer operations and practice onboarding?",
}


def apply(s, op, p, actor, t):
    leads = s.setdefault("leads", [])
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
