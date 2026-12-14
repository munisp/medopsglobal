"""Scoped evidence register. Records filings made through an approved external channel."""

import datetime as dt, re, os
import iq_bridge, regulatory, payer_origin
from common import require
from cms_v28 import digest

OWNERS = {
    "protocol": "Medical director",
    "permitted_use": "Privacy officer",
    "licensing": "Compliance lead",
    "application": "Compliance lead",
    "clinical_review": "Clinical director",
    "parity": "Independent statistician",
    "official_testing": "Certification lead",
    "award": "Compliance lead",
    "audit": "Independent auditor",
    "enrollment": "Payer operations",
    "security": "Security officer",
    "recovery": "Platform operations",
}
COMMON = [
    "protocol",
    "permitted_use",
    "licensing",
    "clinical_review",
    "parity",
    "security",
    "recovery",
]
BY_PRODUCT = {
    "Quality": ["application", "official_testing", "award", "audit"],
    "Risk": ["enrollment", "official_testing", "audit"],
}


def stages(s):
    return COMMON + BY_PRODUCT[s["scope"]["product"]]


def check(s, packet, t):
    r = iq_bridge.signed(packet)
    require(
        r["kind"] == "iq-program-v1"
        and r["study"] == s["id"]
        and r["image"] == os.environ["IMAGE"]
        and r["tenant"] == s["scope"]["tenant"]
    )
    require(
        r["stage"] in stages(s) and r["result"] in ("verified", "withdrawn", "failed")
    )
    require(
        re.fullmatch("[a-f0-9]{64}", r["artifact"])
        and type(r["sequence"]) == int
        and r["sequence"] > 0
    )
    a, b = map(dt.date.fromisoformat, (r["issued"], r["expires"]))
    require(a <= t < b <= a + dt.timedelta(days=366))
    return r


def record(s, packet, t):
    require(not s["scope"]["synthetic"])
    r = check(s, packet, t)
    records = s.setdefault("program", {})
    old = records.get(r["stage"])
    require(not old or r["sequence"] > iq_bridge.signed(old)["sequence"])
    require(
        all(iq_bridge.signed(v)["artifact"] != r["artifact"] for v in records.values())
    )
    if r["stage"] == "clinical_review" and r["result"] == "verified":
        require(s["phase"] == "Accepted" and r["artifact"] == digest(s["metrics"]))
    records[r["stage"]] = packet


def status(s, t):
    results = []
    for k in stages(s):
        packet = s.get("program", {}).get(k)
        value = "missing"
        expiry = None
        if packet:
            try:
                r = check(s, packet, t)
                value = r["result"]
                expiry = r["expires"]
            except (ValueError, KeyError, TypeError):
                value = "expired or invalid"
        results.append(dict(stage=k, owner=OWNERS[k], result=value, expires=expiry))
    return results


def reconcile(s, packet, t):
    require(not s["scope"]["synthetic"] and s["phase"] == "Accepted")
    require(os.environ["IQ_RECEIPT_KEY"] != os.environ["IQ_STEWARD_KEY"])
    r = payer_origin.signed(packet, "IQ_RECEIPT_KEY")
    require(
        r["kind"] == "iq-external-receipt-v1"
        and r["study"] == s["id"]
        and r["tenant"] == s["scope"]["tenant"]
    )
    require(all(re.fullmatch("[a-f0-9]{64}", r[k]) for k in ("file", "evidence")))
    when = dt.date.fromisoformat(r["day"])
    require(dt.date.fromisoformat(s["accepted_on"]) <= when <= t)
    history = s.setdefault("filing_history", [])
    prior = history[-1] if history else None
    require(not any(item["evidence"] == r["evidence"] for item in history))
    if prior:
        require(
            prior["file"] == r["file"] and when >= dt.date.fromisoformat(prior["day"])
        )
    if not prior:
        require(r["stage"] == "Handoff" and r["result"] == "Sent")
        state = "Handoff"
    else:
        state = regulatory.receipt_stage(
            s["scope"]["product"], prior["state"], r["stage"], r["result"]
        )
    history.append(
        dict(
            state=state,
            day=r["day"],
            file=r["file"],
            evidence=r["evidence"],
            packet=packet,
        )
    )


def guidance(s, t):
    checks = status(s, t)
    actions = []
    if s["scope"]["synthetic"]:
        actions.append("Training only. No production release.")
    if s["phase"] == "Adjudication":
        actions.append("Resolve discordant readings before sign-off.")
    if s["phase"] == "Held":
        actions.extend(s["metrics"]["holds"])
    if s["phase"] == "Decision":
        actions.append("Request independent clinical sign-off.")
    if s["phase"] in ("Stopped", "Authorization hold", "Program hold"):
        actions.append("Suspend review and reconcile permissions.")
    for step in checks:
        if step["result"] != "verified":
            actions.append(
                step["owner"] + " to review " + step["stage"].replace("_", " ")
            )
    return dict(
        stages=checks,
        actions=actions,
        filing=s.get("filing_history", [{}])[-1].get("state", "No external receipt"),
        automatic_release=False,
    )


def review_allowed(s, t):
    if s["scope"]["synthetic"]:
        return True
    return all(
        row["result"] == "verified"
        for row in status(s, t)
        if row["stage"]
        in ("protocol", "permitted_use", "licensing", "security", "recovery")
        or (
            row["stage"] in ("clinical_review", "parity")
            and row["stage"] in s.get("program", {})
        )
    )
