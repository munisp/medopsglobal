"""Tenant-scoped supervised revenue operations with a transactional partner outbox."""

import base64, os, json, csv, datetime as dt
from pathlib import Path
from flask import request, abort, jsonify
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from common import require
from cms_v28 import digest
import denial_model, revenue_portfolio as portfolio, revenue_flow as flow


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS revenue_cases(tenant TEXT,id TEXT,rev INTEGER,body TEXT,PRIMARY KEY(tenant,id))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS revenue_encounters(tenant TEXT,fingerprint TEXT,id TEXT,PRIMARY KEY(tenant,fingerprint))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS revenue_log(tenant TEXT,id TEXT,rev INTEGER,actor TEXT,operation TEXT,stamp TEXT,fingerprint TEXT,PRIMARY KEY(tenant,id,rev))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS revenue_receipts(tenant TEXT,receipt TEXT,id TEXT,proof TEXT,PRIMARY KEY(tenant,receipt))"
    )


def verify(envelope, key):
    payload = base64.b64decode(envelope["payload"], validate=True)
    Ed25519PublicKey.from_public_bytes(base64.b64decode(key, validate=True)).verify(
        base64.b64decode(envelope["signature"], validate=True), payload
    )
    return json.loads(payload)


def release(tenant, today):
    import edi_release, exchange

    path = os.getenv("MEDOPS_REVENUE_RELEASE")
    if not path or not os.getenv("MEDOPS_REVENUE_AUTHORITY"):
        abort(403)
    profile = verify(
        json.loads(Path(path).read_bytes()), os.environ["MEDOPS_REVENUE_AUTHORITY"]
    )
    require(
        profile["tenant"] == tenant == os.environ["EDI_TENANT"]
        and profile["payer"] == os.environ["EDI_PAYER"]
    )
    require(
        profile["route"] == exchange.route() and profile["image"] == os.environ["IMAGE"]
    )
    require(
        portfolio.day(profile["issued"])
        <= portfolio.day(today)
        < portfolio.day(profile["expires"])
    )
    require(
        profile["owner"] != profile["reviewer"]
        and profile["partner_key"] != os.environ["MEDOPS_REVENUE_AUTHORITY"]
    )
    require(profile["synthetic"] is False and profile["scope"] == "revenue-partner-v1")
    require(
        portfolio.ref(profile["owner"]).casefold()
        != portfolio.ref(profile["reviewer"]).casefold()
    )
    require(
        all(
            type(profile[name]) is list
            for name in ("operations", "channels", "sites", "ehrs")
        )
    )
    require(
        profile["partner_key"]
        and len(base64.b64decode(profile["partner_key"], validate=True)) == 32
    )
    if profile.get("model"):
        model = profile["model"]
        require(
            model["version"]
            == digest(dict(cells=model["cells"], cutoff=model["cutoff"]))
        )
        require(portfolio.day(model["validation"]["through"]) < portfolio.day(today))
    require(os.environ["EDI_ENABLED"] == "1")
    import analytics_acceptance

    require(not analytics_acceptance.check(tenant, portfolio.day(today)))
    edi_release.verify(profile["route"])
    return profile


def controls(p, profile):
    if profile:
        require(digest(p["rates"]) == profile["rates_hash"])
        model = profile.get("model")
    else:
        model = p.get("model")
    return portfolio.ingest(p["rates"]), model


def install(app, db, identity, products, live):
    @app.route("/revenue", methods=["GET", "POST"])
    def workspace():
        tenant, actor, roles = identity()
        if not (
            "admin" in roles or (live and set(roles) == {"revenue_partner"})
        ) or "Revenue" not in products(tenant):
            abort(403)
        now = dt.datetime.now(dt.timezone.utc)
        today = now.date().isoformat()
        try:
            permit = release(tenant, today) if live else None
            if request.method == "GET":
                if live and "revenue_partner" in roles:
                    abort(403)
                with db() as q:
                    rows = q(
                        "SELECT rev,body FROM revenue_cases WHERE tenant=? ORDER BY id LIMIT 501",
                        (tenant,),
                    ).fetchall()
                return jsonify(
                    cases=[
                        dict(rev=rev, **json.loads(body)) for rev, body in rows[:500]
                    ],
                    more=len(rows) > 500,
                    synthetic=not live,
                )
            p = request.get_json()
            op = p["op"]
            if live and op not in permit["operations"]:
                abort(403)
            if live and "revenue_partner" in roles and op not in ("pull", "receive"):
                abort(403)
            if op == "predict":
                model = permit["model"] if live else p["model"]
                if live:
                    require(p["payer"] == permit["payer"])
                return jsonify(
                    denial_model.predict(
                        model, p["payer"], p["specialty"], p["features"]
                    )
                )
            if op == "portfolio":
                book, _ = controls(p, permit)
                if live:
                    require(p["data"]["as_of"] <= today)
                    require(
                        all(
                            x["payer"] == permit["payer"]
                            and x["site"] in permit["sites"]
                            and x["ehr"] in permit["ehrs"]
                            for x in p["data"]["encounters"]
                            + p["data"].get("ledger", [])
                        )
                    )
                    if "peers" in p["data"]:
                        require(
                            permit["peer_hash"] == digest(p["data"]["peers"])
                            and p["data"]["valid_until"] >= today
                        )
                return jsonify(portfolio.evaluate(book, p["data"]))
            if op == "changes":
                new, _ = controls(p, permit)
                return jsonify(
                    portfolio.changes(portfolio.ingest(p["prior"]), new, today)
                )
            case_id = portfolio.ref(p["id"])
            if op in ("pull", "receive") and live and "revenue_partner" not in roles:
                abort(403)
            if (
                op in ("approve", "return")
                and live
                and ("revenue_reviewer" not in roles or "revenue_partner" in roles)
            ):
                abort(403)
            with db() as q:
                row = q(
                    "SELECT rev,body FROM revenue_cases WHERE tenant=? AND id=?",
                    (tenant, case_id),
                ).fetchone()
                if op == "create":
                    if row:
                        abort(409)
                    book, _ = controls(p, permit)
                    s = flow.create(p, book, actor, today)
                    s["synthetic"] = not live
                    s["namespace"] = digest([tenant, s["policy"]])
                    rev = 0
                else:
                    if not row:
                        abort(404)
                    rev, body = row
                    s = json.loads(body)
                    require(s["synthetic"] == (not live))
                if live:
                    require(
                        s["payer"] == permit["payer"]
                        and s["site"] in permit["sites"]
                        and s["ehr"] in permit["ehrs"]
                    )
                    if op == "create":
                        require(
                            "revenue_intake" in roles and "revenue_partner" not in roles
                        )
                if op == "receive":
                    r = p["response"]
                    if live:
                        signed = verify(r, permit["partner_key"])
                        require(
                            signed["tenant"] == tenant
                            and signed["id"] == case_id
                            and signed["route"] == permit["route"]
                        )
                        r = signed["response"]
                    proof = portfolio.ref(r["receipt"])
                    prior = q(
                        "SELECT id,proof FROM revenue_receipts WHERE tenant=? AND receipt=?",
                        (tenant, proof),
                    ).fetchone()
                    if prior:
                        if prior != (case_id, digest(r)):
                            abort(409)
                        return jsonify(
                            rev=rev,
                            case={"state": s["state"]} if live else s,
                            replay=True,
                        )
                if op == "get":
                    return jsonify(rev=rev, case=s)
                if type(p["rev"]) is not int or rev != p["rev"]:
                    abort(409)
                if op == "pull":
                    if live:
                        require(s["state"] in permit["channels"])
                    require(today >= s.get("next_due", today))
                    if s["state"] in ("Claim", "Appeal") and not s.get("tracking"):
                        require(today <= s["deadline"])
                    return jsonify(
                        rev=rev,
                        endpoint=permit["endpoint"] if live else None,
                        request=flow.outbound(s),
                        tracking=s.get("tracking"),
                        synthetic=not live,
                    )
                if op in ("approve", "return"):
                    flow.review(s, op, p["data"], actor, today)
                elif op == "receive":
                    book, model = controls(p, permit)
                    require(
                        portfolio.match(book, s["payer"], s["code"], s["service"])["id"]
                        == s["policy"]
                    )
                    if live:
                        require(s["state"] in permit["channels"])
                    flow.receive(s, r, book, model, today)
                    if (
                        q(
                            "INSERT INTO revenue_receipts VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                            (tenant, proof, case_id, digest(r)),
                        ).rowcount
                        != 1
                    ):
                        abort(409)
                else:
                    require(op == "create")
                stamp = now.isoformat()
                s["audit"] = digest([s, actor, op, stamp, rev + 1, digest(p)])
                body = json.dumps(s, allow_nan=False)
                if not rev:
                    key = digest([s[k] for k in ("site", "ehr", "appointment", "code")])
                    if (
                        q(
                            "INSERT INTO revenue_encounters VALUES(?,?,?) ON CONFLICT DO NOTHING",
                            (tenant, key, case_id),
                        ).rowcount
                        != 1
                    ):
                        abort(409)
                    updated = q(
                        "INSERT INTO revenue_cases VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                        (tenant, case_id, 1, body),
                    )
                else:
                    updated = q(
                        "UPDATE revenue_cases SET body=?,rev=rev+1 WHERE tenant=? AND id=? AND rev=?",
                        (body, tenant, case_id, rev),
                    )
                if updated.rowcount != 1:
                    abort(409)
                q(
                    "INSERT INTO revenue_log VALUES(?,?,?,?,?,?,?)",
                    (tenant, case_id, rev + 1, actor, op, stamp, s["audit"]),
                )
                return jsonify(
                    rev=rev + 1,
                    case={"state": s["state"]} if live and op == "receive" else s,
                )
        except (
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            KeyError,
            InvalidSignature,
            OSError,
            OverflowError,
            csv.Error,
        ):
            abort(422)
