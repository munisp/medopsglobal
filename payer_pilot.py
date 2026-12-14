"""Compare a frozen plan baseline to accepted, adjudicated validation findings."""

import datetime as dt, re, time, uuid
from flask import request, abort, jsonify
from common import require
from cms_v28 import digest
import payer_origin, payer_study, payer_reports, payer_audit, payer_exchange


def score(s, packet, t):
    scope = s["scope"]
    r = payer_origin.signed(packet)
    require(
        s["phase"] == "Accepted"
        and not scope["synthetic"]
        and not payer_exchange.followup(s, t)
    )
    require(
        r["kind"] == "iq-pilot-v1"
        and r["study"] == s["id"]
        and r["tenant"] == scope["tenant"]
    )
    require(
        dt.date.fromisoformat(s["accepted_on"]) <= dt.date.fromisoformat(r["day"]) <= t
    )
    source = payer_origin.signed(s["provenance"])
    baseline = r["baseline"]
    require(
        source["baseline"] == scope["baseline"] == digest(baseline)
        and source["cohort"] == scope["cohort"]
    )
    require(set(baseline) == set(s["values"]) and len(baseline) >= 300)
    metrics = payer_study.metrics(s)
    require(metrics["threshold_met"] and digest(metrics) == digest(s["metrics"]))
    corrected = introduced = both_wrong = different = 0
    for member, iq in s["values"].items():
        previous = baseline[member]
        require(previous in payer_study.LABELS[scope["product"]])
        a, b = [s["reviews"][member][role]["label"] for role in payer_study.READERS]
        truth = a if a == b else s["resolutions"][member]["label"]
        different += previous != iq
        corrected += previous != truth and iq == truth
        introduced += previous == truth and iq != truth
        both_wrong += previous != truth and iq != truth
    n = len(baseline)
    for k in ("baseline_seconds", "iq_seconds", "hourly_cents", "pilot_fee_cents"):
        require(type(r[k]) == int and 0 <= r[k] <= 10**10)
    require(0 < r["baseline_seconds"] <= 86400 * n and 0 < r["iq_seconds"] <= 86400 * n)
    seconds = r["baseline_seconds"] - r["iq_seconds"]
    return dict(
        study=s["id"],
        revision=len(s["audit"]),
        cases=n,
        disagreements=different,
        corrected=corrected,
        introduced=introduced,
        both_wrong=both_wrong,
        baseline_errors=corrected + both_wrong,
        iq_errors=introduced + both_wrong,
        review_seconds_saved=seconds,
        estimated_net_cents=seconds * r["hourly_cents"] // 3600 - r["pilot_fee_cents"],
        evidence=digest(r),
        production_approved=False,
    )


def install(app, db, identity, tenant, demo, clock):
    @app.post("/pilot")
    def pilot():
        actor, role = identity()
        if demo or role not in ("sponsor", "compliance"):
            abort(403)
        p = request.get_json()
        try:
            ident = p["id"]
            require(re.fullmatch("[a-f0-9]{64}", ident) and type(p["revision"]) == int)
            with db() as q:
                row = q(
                    "SELECT rev,body FROM iq_studies WHERE tenant=? AND id=? FOR UPDATE",
                    (tenant, ident),
                ).fetchone()
                require(row and row[0] == p["revision"])
                t = clock()
                study = payer_audit.checked(q, tenant, ident, *row)
                payer_reports.current(q, study, row[0], actor, role, t, False, tenant)
                result = score(study, p["packet"], t)
                q(
                    "INSERT INTO iq_report_events VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        uuid.uuid4().hex,
                        tenant,
                        ident,
                        row[0],
                        payer_origin.principal(tenant, actor),
                        role,
                        "pilot",
                        "allowed",
                        digest(result),
                        int(time.time()),
                    ),
                )
                return jsonify(result)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            OverflowError,
        ):
            abort(403)
