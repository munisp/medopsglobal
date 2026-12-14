"""Steward-signed monthly analytics with separately approved PMPM statements."""

import json, datetime as dt, os
from flask import request, abort, jsonify
from payer_population import forecast, validate
from payer_origin import signed
from cms_v28 import digest
from common import require
import iq_bridge, payer_ledger, payer_reconcile


def init(q):
    payer_ledger.init(q)
    payer_reconcile.init(q)
    q(
        "CREATE TABLE IF NOT EXISTS iq_months(tenant TEXT,plan TEXT,month TEXT,measure TEXT,actor TEXT,body TEXT,PRIMARY KEY(tenant,plan,month,measure))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS iq_invoices(tenant TEXT,plan TEXT,month TEXT,body TEXT,PRIMARY KEY(tenant,plan,month))"
    )


def invoice(report, contract, t):
    validate(report)
    require(report["classification"] == "retrospective")
    r = iq_bridge.signed(contract)
    require(
        r["kind"] == "iq-pmpm-v1"
        and r["tenant"] == report["tenant"]
        and r["plan"] == report["plan"]
        and r["currency"] == "USD"
    )
    start, end = map(dt.date.fromisoformat, (r["start"], r["end"]))
    month = dt.date.fromisoformat(report["month"] + "-01")
    require(
        start.day == end.day == 1 and start <= month < end and month < t.replace(day=1)
    )
    cents = r["unit_cents"]
    require(type(cents) == int and 0 < cents <= 100000)
    return dict(
        tenant=r["tenant"],
        plan=r["plan"],
        month=report["month"],
        member_months=report["totals"]["members"],
        currency="USD",
        unit_cents=cents,
        total_cents=report["totals"]["members"] * cents,
        contract=digest(contract),
        source=digest(report),
        status="Approved statement",
        issued=str(t),
    )


def reconcile(q, key, inv, today):
    """Reconstruct an approved statement from signed source records before use."""
    statement = inv["statement"]
    issued = dt.date.fromisoformat(statement["issued"])
    require(issued <= today)
    rows = q(
        "SELECT actor,body FROM iq_months WHERE tenant=? AND plan=? AND month=?", key
    ).fetchall()
    for actor, body in rows:
        payload = json.loads(body)
        if digest(payload["report"]) != statement["source"]:
            continue
        source = payer_reconcile.source(payload)
        require(digest(source) == statement["source"] and actor != inv["actor"])
        require((source["tenant"], source["plan"], source["month"]) == key)
        require(digest(invoice(source, inv["contract"], issued)) == digest(statement))
        return statement
    raise ValueError("Statement source unavailable")


def training(tenant):
    return dict(
        kind="iq-month-v1",
        tenant=tenant,
        plan="Example",
        measure="DEMO-Q",
        month="2025-12",
        classification="synthetic",
        version="training",
        input=digest("test"),
        totals=dict(
            members=2000,
            eligible=1600,
            excluded=100,
            met=1100,
            gaps=400,
            prior_raf=18000000,
            current_raf=19000000,
            allowed_cents=87000000,
            paid_cents=68000000,
        ),
    )


def install(app, db, identity, tenant, demo, clock):
    @app.route("/portfolio", methods=["GET", "POST"])
    def portfolio():
        actor, role = identity()
        if role not in ("sponsor", "director", "compliance"):
            abort(403)
        try:
            with db() as q:
                if request.method == "GET":
                    page = int(request.args.get("page", "0"))
                    require(0 <= page <= 100000)
                    params = [tenant]
                    clause = ""
                    for k in ("plan", "measure", "month"):
                        value = request.args.get(k)
                        if value:
                            require(len(value) <= 64)
                            clause += " AND m." + k + "=?"
                            params.append(value)
                    rows = q(
                        "SELECT m.body,i.body FROM iq_months m LEFT JOIN iq_invoices i ON m.tenant=i.tenant AND m.plan=i.plan AND m.month=i.month WHERE m.tenant=?"
                        + clause
                        + " ORDER BY m.month DESC,m.plan,m.measure LIMIT 25 OFFSET ?",
                        (*params, page * 24),
                    ).fetchall()
                    months = []
                    ledgers = {}
                    for r, i in rows[:24]:
                        payload = json.loads(r)
                        report = payload["report"]
                        if not demo:
                            payer_reconcile.source(payload)
                        require(report["tenant"] == tenant)
                        key = (tenant, report["plan"], report["month"])
                        statement = json.loads(i)["statement"] if i else None
                        if statement and key not in ledgers:
                            reconcile(q, key, json.loads(i), clock())
                            events = payer_ledger.read(q, key)
                            require(
                                all(e["invoice"] == digest(statement) for e in events)
                            )
                            ledgers[key] = payer_ledger.summary(statement, events)
                            ledgers[key]["bank"] = payer_reconcile.balances(
                                q, key, events, clock()
                            )
                        months.append(
                            dict(
                                report=report,
                                fingerprint=digest(report),
                                corrected="previous" in payload,
                                statement=statement,
                                ledger=ledgers.get(key),
                            )
                        )
                    return jsonify(more=len(rows) > 24, months=months)
                p = request.get_json()
                op = p["action"]
                if op == "correct":
                    if demo or role != "sponsor":
                        abort(403)
                    return jsonify(
                        payer_reconcile.correct(
                            q,
                            (tenant, p["plan"], p["month"], p["measure"]),
                            p["packet"],
                            actor,
                            clock(),
                        )
                    )
                if op == "bank":
                    if demo or role != "compliance":
                        abort(403)
                    return jsonify(
                        payer_reconcile.match(
                            q,
                            (tenant, p["plan"], p["month"]),
                            p["packet"],
                            actor,
                            clock(),
                            reconcile,
                        )
                    )
                if op == "post":
                    if role != "sponsor" or demo:
                        abort(403)
                    return jsonify(
                        payer_ledger.record(
                            q,
                            (tenant, p["plan"], p["month"]),
                            p["packet"],
                            actor,
                            clock(),
                            reconcile,
                        )
                    )
                if op == "import":
                    if role != "sponsor":
                        abort(403)
                    packet = None if demo else p["packet"]
                    report = training(tenant) if demo else signed(packet)
                    validate(report)
                    require(report["tenant"] == tenant)
                    key = (tenant, report["plan"], report["month"])
                    if not demo:
                        q("SELECT pg_advisory_xact_lock(hashtext(?))", (digest(key),))
                    peers = q(
                        "SELECT body FROM iq_months WHERE tenant=? AND plan=? AND month=?",
                        key,
                    ).fetchall()
                    for peer in peers:
                        other = json.loads(peer[0])["report"]
                        require(
                            other["classification"] == report["classification"]
                            and all(
                                other["totals"][k] == report["totals"][k]
                                for k in (
                                    "members",
                                    "prior_raf",
                                    "current_raf",
                                    "allowed_cents",
                                    "paid_cents",
                                )
                            )
                        )
                    saved = q(
                        "INSERT INTO iq_months VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                        (
                            *key,
                            report["measure"],
                            actor,
                            json.dumps(dict(report=report, packet=packet)),
                        ),
                    )
                    if saved.rowcount != 1:
                        abort(409)
                    return jsonify(report)
                key = (tenant, p["plan"], p["month"])
                if op == "approve" and not demo:
                    q("SELECT pg_advisory_xact_lock(hashtext(?))", (digest(key),))
                row = q(
                    "SELECT actor,body FROM iq_months WHERE tenant=? AND plan=? AND month=? AND measure=?",
                    (*key, p["measure"]),
                ).fetchone()
                if not row:
                    abort(404)
                payload = json.loads(row[1])
                report = payload["report"]
                if not demo:
                    payer_reconcile.source(payload)
                if op == "scenario":
                    return jsonify(forecast(report, p["assumptions"]))
                if op != "approve" or demo or role != "compliance" or row[0] == actor:
                    abort(403)
                if p.get("fingerprint") != digest(report):
                    abort(409)
                statement = invoice(report, p["contract"], clock())
                saved = q(
                    "INSERT INTO iq_invoices VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                    (
                        *key,
                        json.dumps(
                            dict(
                                statement=statement, actor=actor, contract=p["contract"]
                            )
                        ),
                    ),
                )
                if saved.rowcount != 1:
                    abort(409)
                return jsonify(statement)
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            abort(422)
