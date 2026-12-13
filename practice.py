"""Commercial readiness for one isolated practice and payer deployment."""

import re
from collections import Counter
from common import require, text, date, uid, find, cents
import os

ACTIONS = {"practice_setup", "practice_evidence", "practice_sign", "practice_cost"}
STEPS = (
    "Contract",
    "Privacy",
    "Data mapping",
    "Coding",
    "Payer enrollment",
    "Clearinghouse",
    "Remittance",
    "Treasury",
    "Recovery",
    "Pilot acceptance",
)


def apply(s, action, p, t, actor, live):
    if action == "practice_setup":
        require(not s.get("practice"), "Use an isolated deployment per practice")
        if live and os.getenv("MODE") == "deployed":
            require(
                text(p, "payer") == os.getenv("EDI_PAYER"), "Check the EDI payer ID"
            )
        color = text(p, "color", 7)
        require(re.fullmatch("#[a-fA-F0-9]{6}", color), "Enter a six-digit hex color")
        s["practice"] = dict(
            brand=text(p, "brand", 60),
            color=color,
            payer=text(p, "payer"),
            reference=text(p, "reference"),
            evidence=[],
            periods=[],
        )
        return
    practice = s.get("practice")
    require(practice, "Register the practice first")
    if action == "practice_evidence":
        step = text(p, "step")
        require(step in STEPS and date(p, "expires") > t)
        practice["evidence"].append(
            dict(
                id=uid(),
                step=step,
                ref=text(p, "reference"),
                expires=str(date(p, "expires")),
                actor=actor,
                added=str(t),
            )
        )
    elif action == "practice_sign":
        r = find(practice["evidence"], p)
        require(
            not r.get("reviewer") and r["expires"] > str(t) and p["check"] == "Verified"
        )
        require(
            not live or r["actor"] != actor, "A different administrator must verify"
        )
        r.update(reviewer=actor, ticket=text(p, "ticket"), signed=str(t))
    else:
        from suite import amount

        period = text(p, "period")
        require(
            re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period) and period <= str(t)[:7]
        )
        require(
            not any(r["period"] == period for r in practice["periods"]),
            "Month already recorded",
        )
        minutes = int(text(p, "minutes", 8))
        require(0 <= minutes <= 10000000)
        cost = (minutes * cents(p, "hourly") + 30) // 60 + amount(p, "direct")
        revenue = amount(p, "revenue")
        practice["periods"].append(
            dict(
                period=period,
                minutes=minutes,
                cost=cost,
                revenue=revenue,
                profit=revenue - cost,
                reference=text(p, "reference"),
                actor=actor,
            )
        )


def dashboard(s, t):
    x = s.get("practice")
    if not x:
        return dict(steps=list(STEPS))
    latest = {r["step"]: r for r in x["evidence"]}
    missing = [
        k
        for k in STEPS
        if k not in latest
        or not latest[k].get("reviewer")
        or latest[k]["expires"] <= str(t)
    ]
    visits = Counter(v["state"] for v in s.get("visits", []))
    return dict(
        brand=x["brand"],
        color=x["color"],
        payer=x["payer"],
        steps=list(STEPS),
        missing=missing,
        latest=list(latest.values()),
        periods=sorted(x["periods"], key=lambda r: r["period"], reverse=True),
        visits=dict(visits),
    )
