"""Authorize each issue and online verification against the current locked study."""

import json, time, uuid, re
from flask import request, jsonify, abort
import payer_protocol, payer_study, payer_origin, payer_program, payer_audit
from cms_v28 import digest
from common import require


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS iq_report_events(event TEXT PRIMARY KEY,tenant TEXT,study TEXT,revision INTEGER,principal TEXT,role TEXT,operation TEXT,decision TEXT,fingerprint TEXT,at_time BIGINT)"
    )
    q(
        "CREATE INDEX IF NOT EXISTS iq_report_history ON iq_report_events(tenant,study,at_time)"
    )


def allowed(s, t):
    return (
        s["phase"] == "Accepted"
        and not s["scope"]["synthetic"]
        and s["metrics"]["threshold_met"]
        or s["phase"] == "Held"
        and s["scope"]["synthetic"]
    ) and payer_program.review_allowed(s, t)


def current(q, s, rev, actor, role, t, demo, tenant):
    require(role in ("sponsor", "director", "compliance"))
    require(
        s["scope"]["tenant"] == tenant
        and payer_origin.permitted(s["scope"], role, actor)
    )
    require(allowed(s, t) and rev == len(s["audit"]))
    if not demo:
        payer_protocol.verify(s["scope"], s["authorization"], t, s["provenance"])
    rows = q(
        "SELECT event FROM iq_trail WHERE tenant=? AND id=? ORDER BY rev",
        (tenant, s["id"]),
    ).fetchall()
    return payer_audit.verify(s, [json.loads(row[0]) for row in rows])


def install(app, db, identity, tenant, demo, clock):
    @app.post("/reports")
    def reports():
        actor, role = identity()
        body = request.get_json()
        if (
            not isinstance(body, dict)
            or body.get("operation") not in ("issue", "verify")
            or not isinstance(body.get("id"), str)
            or not re.fullmatch("[a-f0-9]{64}", body["id"])
            or type(body.get("revision")) != int
        ):
            abort(400)
        ident = body["id"]
        op = body["operation"]
        principal = payer_origin.principal(tenant, actor)
        event = uuid.uuid4().hex
        denied = 403
        output = None
        fingerprint = None
        rev = 0
        with db() as q:
            row = q(
                "SELECT rev,body FROM iq_studies WHERE tenant=? AND id=?"
                + ("" if demo else " FOR UPDATE"),
                (tenant, ident),
            ).fetchone()
            try:
                require(row)
                rev = row[0]
                s = json.loads(row[1])
                require(s["id"] == ident)
                audit = current(q, s, rev, actor, role, clock(), demo, tenant)
                if rev != body["revision"]:
                    denied = 409
                    raise ValueError()
                report = payer_study.report(s)
                base = dict(
                    id=ident,
                    revision=rev,
                    report=report,
                    scope=digest(report),
                    audit=audit,
                    phase=s["phase"],
                    classification=(
                        "Synthetic training only"
                        if s["scope"]["synthetic"]
                        else "Retrospective validation only"
                    ),
                    production_approved=False,
                )
                if op == "issue":
                    result = dict(base, issuance=event, issued_at=int(time.time()))
                    fingerprint = digest(result)
                    output = result
                else:
                    candidate = body["document"]
                    fingerprint = digest(candidate)
                    require(all(candidate[k] == v for k, v in base.items()))
                    require(
                        q(
                            "SELECT 1 FROM iq_report_events WHERE tenant=? AND study=? AND event=? AND fingerprint=? AND operation='issue' AND decision='allowed'",
                            (tenant, ident, candidate["issuance"], fingerprint),
                        ).fetchone()
                    )
                    output = dict(valid=True, revision=rev, production_approved=False)
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                OverflowError,
                RecursionError,
            ):
                output = None
            q(
                "INSERT INTO iq_report_events VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    event,
                    tenant,
                    ident,
                    rev,
                    principal,
                    role,
                    op,
                    "allowed" if output else "denied",
                    fingerprint,
                    int(time.time()),
                ),
            )
        if not output:
            abort(denied)
        return jsonify(output)
