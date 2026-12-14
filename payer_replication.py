"""Compare two accepted cohorts without exposing patient or reviewer identifiers."""

import re, time, uuid
from flask import request, abort, jsonify
import payer_audit, payer_origin, payer_program, payer_reports, payer_study, payer_exchange
from cms_v28 import digest
from common import require


def compare(first, second, t):
    a, b = first["scope"], second["scope"]
    for k in (
        "tenant",
        "plan",
        "product",
        "protocol",
        "year",
        "segment",
        "target",
        "version",
        "thresholds",
        "image",
        "study_version",
    ):
        require(a[k] == b[k])
    require(a["source"] != b["source"] and a["cohort"] != b["cohort"])
    require(set(first["values"]).isdisjoint(second["values"]))
    clinical = ("reader1", "reader2", "director", "adjudicator")
    require({a["roster"][k] for k in clinical}.isdisjoint(b["roster"].values()))
    require({b["roster"][k] for k in clinical}.isdisjoint(a["roster"].values()))
    cohorts = []
    for s in (first, second):
        require(
            s["phase"] == "Accepted"
            and not s["scope"]["synthetic"]
            and payer_program.review_allowed(s, t)
        )
        require(not payer_exchange.followup(s, t))
        metrics = payer_study.metrics(s)
        require(digest(metrics) == digest(s["metrics"]) and metrics["threshold_met"])
        missing = [
            x["stage"] for x in payer_program.status(s, t) if x["result"] != "verified"
        ]
        try:
            payer_study.verify(s, s["packet"], t)
        except (ValueError, TypeError, KeyError, AttributeError):
            missing.append("qualification")
        cohorts.append(
            dict(
                study=s["id"],
                revision=len(s["audit"]),
                cases=metrics["cases"],
                pending=missing,
            )
        )
    changes = []
    for left, right in zip(
        first["metrics"]["by_class"], second["metrics"]["by_class"], strict=True
    ):
        changes.append(
            dict(
                label=left["label"],
                precision_lower_change_bps=right["precision_lower"]
                - left["precision_lower"],
                recall_lower_change_bps=right["recall_lower"] - left["recall_lower"],
            )
        )
    return dict(
        cohorts=cohorts,
        changes=changes,
        production_approved=False,
        scope="Retrospective comparison only",
    )


def install(app, db, identity, tenant, demo, clock):
    @app.post("/replication")
    def replicate():
        actor, role = identity()
        if demo or role != "compliance":
            abort(403)
        payload = request.get_json()
        t = clock()
        try:
            ids = [payload["id"], payload["replica"]]
            require(
                ids[0] != ids[1] and all(re.fullmatch("[a-f0-9]{64}", x) for x in ids)
            )
            require(type(payload["revision"]) == int)
            with db() as q:
                studies = {}
                for ident in sorted(ids):
                    row = q(
                        "SELECT rev,body FROM iq_studies WHERE tenant=? AND id=? FOR UPDATE",
                        (tenant, ident),
                    ).fetchone()
                    require(row)
                    rev, body = row
                    s = payer_audit.checked(q, tenant, ident, rev, body)
                    payer_reports.current(q, s, rev, actor, role, t, False, tenant)
                    studies[ident] = s
                require(payload["revision"] == len(studies[ids[0]]["audit"]))
                result = compare(studies[ids[0]], studies[ids[1]], t)
                for x in result["cohorts"]:
                    q(
                        "INSERT INTO iq_report_events VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (
                            uuid.uuid4().hex,
                            tenant,
                            x["study"],
                            x["revision"],
                            payer_origin.principal(tenant, actor),
                            role,
                            "replication",
                            "allowed",
                            digest(result),
                            int(time.time()),
                        ),
                    )
                return jsonify(result)
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            RecursionError,
            OverflowError,
        ):
            abort(403)
