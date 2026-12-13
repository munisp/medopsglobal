"""Per-tenant supervisor. A promotion can narrow existing permissions only."""

import os, json, time, hashlib
from common import require, text
import assurance, reliability, integrations

MODES = ("shadow", "supervised", "exception")
ACTIONS = {
    "slo_import",
    "mode_request",
    "mode_approve",
    "mode_restrict",
    "mode_reject",
    "status_once",
}
WORKERS = (
    ("Intake", "FHIR and X12 intake", "Review unmatched imports"),
    ("Eligibility", "Eligibility requests", "Review inactive or uncertain coverage"),
    ("Coding", "Dated catalog edits", "Resolve exceptions"),
    ("Authorization", "Authorization and X217", "Verify determinations"),
    ("Denial intelligence", "Risk scoring", "Review flags and missing outcomes"),
    ("Clinical evidence", "Document references", "Confirm clinical relevance"),
    ("Appeals", "Draft assembly", "Approve evidence and release"),
    ("Contracts", "Encounter pricing", "Verify shortfalls"),
    ("Receivables", "Follow-up scheduling", "Escalate late cases"),
    ("Reconciliation", "ERA and deposit matching", "Resolve differences"),
    ("Billing", "Fee and credit calculations", "Review financial release"),
    ("Compliance", "Release evidence", "Independent approval"),
    ("Quality", "Outcome monitoring", "Validate performance"),
    ("Operations", "Temporal and delivery monitoring", "Resolve incidents"),
)


def read(s):
    return s.get("automation", {})


def alerts(q, t, s, today):
    counts = {}

    def add(role, n):
        if n:
            counts[role] = counts.get(role, 0) + n

    add(
        "Coding",
        sum(
            c["state"] != "Verified"
            or bool(c.get("audit") and not c["audit"].get("result"))
            for c in s.get("charts", [])
        ),
    )
    add("Coding", sum(v["state"] == "Review" for v in s.get("visits", [])))
    for r in s["items"] + s.get("screens", []):
        for x in r.get("requests", []):
            if x["state"] == "review":
                add(
                    {
                        "eligibility": "Eligibility",
                        "authorization": "Authorization",
                        "appeal": "Appeals",
                    }.get(x["kind"], "Receivables"),
                    1,
                )
        if r.get("proposed"):
            add("Authorization", 1)
        if r.get("state") == "Review":
            add("Appeals", 1)
        if r.get("follow", {}).get("alert") and r["state"] != "Closed":
            add("Receivables", 1)
        if r.get("state") not in ("Closed", "Filed") and r.get("due", "9999") < today:
            add("Overdue", 1)
        if not r.get("outcome") and (r.get("risk") or {}).get("score", 0) >= 70:
            add("Denial intelligence", 1)
    for _, role, _ in recommendations(s, today):
        if role in ("Billing", "Compliance", "Clinical evidence", "Eligibility"):
            add(role, 1)
    add(
        "Quality",
        sum(1 for r in s.get("screens", []) if r.get("outcome") and not r.get("risk")),
    )
    add(
        "Contracts",
        sum(1 for x in s.get("audits", []) if x.get("gap") and not x.get("claim")),
    )
    add("Coding", sum(1 for x in s.get("proposals", []) if not x.get("result")))
    for state, n in q(
        "SELECT state,count(*) FROM edi_files WHERE tenant=? GROUP BY state", (t,)
    ).fetchall():
        if state in ("review", "uncertain", "quarantined", "blocked"):
            add("Intake", n)
    add(
        "Reconciliation",
        q(
            "SELECT count(*) FROM edi_credits WHERE tenant=? AND state='review'", (t,)
        ).fetchone()[0],
    )
    add("Operations", len(integrations.status(q, t)["warnings"]))
    return counts


def measure(s, t, now):
    packet = read(s).get("packet")
    if not packet:
        return None
    try:
        return reliability.decode(packet, t, now)
    except ValueError:
        return None


def status(q, t, s, today, now=None):
    now = int(time.time()) if now is None else now
    mode = read(s).get("mode", "shadow")
    d = measure(s, t, now)
    checks = reliability.evaluate(d)
    counts = alerts(q, t, s, today)
    reasons = []
    if os.getenv("MODE") == "deployed":
        import practice, datetime

        import certification

        issue = certification.status(s, t)["issue"]
        if issue:
            reasons.append(issue)
        onboarding = practice.dashboard(s, datetime.date.fromisoformat(today))
        if onboarding.get("missing", True):
            reasons.append("Practice onboarding incomplete or expired")
        if onboarding.get("payer") != os.getenv("EDI_PAYER"):
            reasons.append("Practice payer does not match EDI route")
    if not d:
        reasons.append("Fresh signed measurements required")
    else:
        for key, msg in (
            ("verified_restore", "Recovery unverified"),
            ("financial_reconciled", "Reconciliation incomplete"),
            ("complete", "Incomplete coverage"),
        ):
            if not d[key]:
                reasons.append(msg)
        if mode != "shadow" and d["end"] > read(s)["since"] and d["phase"] != mode:
            if (
                d["phase"] != "mixed"
                or d["end"] - reliability.WINDOW >= read(s)["since"]
            ):
                reasons.append("Unexpected observation phase")
        if d["kind"] != "production":
            reasons.append("Exercise evidence only")
        if d["transactions"] < 1000 or min(d["tp"] + d["fp"], d["tp"] + d["fn"]) < 100:
            reasons.append("Insufficient reviewed transactions or denial labels")
        reasons.extend(c["label"] for c in checks if c["status"] != "Pass")
    if s.get("paused") or assurance.paused(q, t):
        reasons.append("Dispatch paused")
    for role in ("Operations", "Overdue", "Reconciliation"):
        if counts.get(role):
            reasons.append(role + " exception")
    if q(
        "SELECT 1 FROM edi_files WHERE tenant=? AND (state='uncertain' OR (state='sending' AND updated<?)) LIMIT 1",
        (t, now - 1800),
    ).fetchone():
        reasons.append("Uncertain EDI delivery")
    if any(
        x["state"] == "review"
        for r in s["items"] + s.get("screens", [])
        for x in r.get("requests", [])
    ):
        reasons.append("Unresolved partner delivery")
    if mode != "shadow" and read(s).get("binding") != reliability.route():
        reasons.append("Route changed")
    if mode != "shadow":
        import edi_release, exchange

        try:
            require(os.getenv("AUTOMATION_TENANT") == t)
            edi_release.verify(exchange.route())
        except ValueError:
            reasons.append("Production permit unavailable")
    active = mode if not reasons else "shadow"
    return dict(
        mode=mode,
        effective=active,
        issues=reasons,
        checks=checks,
        counts=counts,
        end=d["end"] if d else None,
        phase=d["phase"] if d else None,
        workers=WORKERS,
        pending=read(s).get("pending", {}).get("mode"),
        incident=read(s).get("incident"),
    )


def require_send(q, t, s, today, automatic=False):
    a = status(q, t, s, today)
    require(
        a["effective"]
        in (("exception",) if automatic else ("supervised", "exception")),
        "Automation release held",
    )


def edi_gate(q, t):
    import datetime as dt

    lock = " FOR UPDATE" if os.getenv("DATABASE_URL") else ""
    row = q("SELECT body FROM spaces WHERE tenant=?" + lock, (t,)).fetchone()
    require(row, "Initialize the practice first")
    require_send(q, t, json.loads(row[0]), str(dt.datetime.now(dt.timezone.utc).date()))


def demote(q, t, s, reason, now):
    a = s.setdefault("automation", {})
    a.update(mode="shadow", since=now, incident=reason)
    a.pop("pending", None)
    import exchange

    for (uid,) in q(
        "SELECT id FROM edi_files WHERE tenant=? AND state='queued'", (t,)
    ).fetchall():
        if q(
            "UPDATE edi_files SET state='pending',updated=? WHERE tenant=? AND id=? AND state='queued'",
            (now, t, uid),
        ).rowcount:
            exchange.log(q, t, uid, "supervisor", "approval_reset")
    for r in s["items"] + s.get("screens", []):
        for x in r.get("requests", []):
            if x["state"] == "queued":
                x.update(state="cancelled")
        f = r.get("follow")
        if f:
            f["auto"] = False


def assess(q, t, s, today, now):
    report = status(q, t, s, today, now)
    if report["mode"] != "shadow" and report["issues"]:
        demote(q, t, s, ", ".join(report["issues"]), now)
        return True
    return False


def apply(q, t, s, op, p, actor, today, now=None):
    now = int(time.time()) if now is None else now
    a = s.setdefault("automation", {})
    current = a.get("mode", "shadow")
    if op == "slo_import":
        packet = text(p, "packet", 25000)
        d = reliability.decode(packet, t, now)
        require(d["end"] > a.get("end", 0), "Use a newer observation window")
        if current != "shadow" and not measure(s, t, now):
            demote(q, t, s, "Monitoring continuity lost", now)
        a.update(packet=packet, end=d["end"])
        a.pop("pending", None)
        assess(q, t, s, today, now)
        return
    ticket = text(p, "ticket")
    if op == "mode_restrict":
        demote(q, t, s, "Manual restriction", now)
    elif op == "mode_reject":
        require(a.pop("pending", None), "No pending request")
    else:
        report = status(q, t, s, today, now)
        require(not report["issues"], "Resolve reliability exceptions first")
        require(
            current != "exception" and report["phase"] == current,
            "Require evidence from current phase",
        )
        if current == "shadow" and a.get("incident"):
            require(report["end"] > a["since"], "Refresh measurements after incident")
        if current == "supervised":
            require(
                report["end"] - reliability.WINDOW >= a["since"],
                "Complete supervised observation window",
            )
        target = MODES[MODES.index(current) + 1]
        require(text(p, "mode") == target, "Advance one phase at a time")
        if op == "mode_request":
            require(not a.get("pending"), "Review the existing request")
            a["pending"] = dict(actor=actor, ticket=ticket, mode=target, stamp=now)
        elif op == "mode_approve":
            req = a.get("pending")
            require(
                req
                and req["actor"] != actor
                and req["mode"] == target
                and 0 <= now - req["stamp"] < 86400,
                "Independent approval required",
            )
            require(os.getenv("AUTOMATION_TENANT") == t)
            import edi_release, exchange

            edi_release.verify(exchange.route())
            a.update(mode=target, since=now, binding=reliability.route(), incident=None)
            del a["pending"]
        else:
            raise ValueError("Unknown mode operation")
    a.setdefault("history", []).append(
        dict(
            action=op,
            actor=actor,
            ticket=ticket,
            at=now,
            end=a.get("end"),
            mode=a.get("mode", "shadow"),
        )
    )


def sync_report(change):
    """Only consume externally signed artifacts. Never sign in the application."""
    path = os.getenv("MEDOPS_SLO_FILE")
    tenant = os.getenv("AUTOMATION_TENANT")
    if not (path and tenant):
        return
    with open(path, encoding="utf-8") as f:
        raw = f.read(25001).strip()
    require(0 < len(raw) <= 25000)
    change(
        tenant,
        "monitor",
        "slo_import",
        {"packet": raw},
        key="slo-" + hashlib.sha256(raw.encode()).hexdigest(),
    )


def recommendations(s, today):
    """Materialize internal operating tasks. No model output authorizes a send."""
    for r in s.get("screens", []):
        if r.get("outcome"):
            continue
        import suite

        for flag in suite.evaluate(s, r, today):
            role = (
                "Authorization"
                if "uthorization" in flag
                else ("Eligibility" if "eligibility" in flag else "Denial intelligence")
            )
            yield r["id"], role, dict(
                next=flag + ". Review the service and supporting evidence.",
                stage="Screening",
                reason="Prevention",
            )
    for r in s.get("audits", []):
        if r.get("gap") and not r.get("claim"):
            yield r["id"], "Contracts", dict(
                next="Check the contract version and payment offsets before opening a recovery.",
                stage="Review",
                reason="Underpayment",
                revision=r["contract"],
            )
    for r in s.get("proposals", []):
        if not r.get("result"):
            yield r["id"], "Coding", dict(
                next="Check the effective date, procedure and rule version.",
                stage="Review",
                reason="Policy",
            )
    for r in s["items"]:
        if r.get("terms"):
            import suite

            diff = suite.fee(s, r) - sum(x["cents"] for x in r.get("fees", []))
            if diff:
                yield r["id"], "Billing", dict(
                    next="Verify the agreement, baseline and net signed recovery before posting a fee or credit.",
                    stage="Review",
                    reason="Reconciliation",
                    revision=hashlib.sha256(str(diff).encode()).hexdigest(),
                )
        if r.get("requests") and r["requests"][-1]["state"] == "review":
            yield r["id"], "Operations", dict(
                next="Reconcile uncertain partner delivery. Do not resend.",
                stage="Review",
                reason="Receipt",
                revision=r["requests"][-1]["id"],
            )
        if r.get("documents") and r["state"] == "Investigate":
            yield r["id"], "Clinical evidence", dict(
                next="Confirm document relevance and source version before drafting.",
                stage="Review",
                reason="Evidence",
                revision=r["documents"][-1]["digest"],
            )
    if read(s).get("incident"):
        yield "supervisor", "Compliance", dict(
            next="Inspect the automation hold and confirm incident remediation before release.",
            stage="Shadow",
            reason="Hold",
            revision=read(s).get("since"),
        )
