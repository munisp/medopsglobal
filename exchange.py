"""Encrypted EDI queue and route-specific delivery. No automatic retransmission."""

import os
import json
import hashlib
import uuid
import time
from urllib.parse import urlsplit
import requests
import edi_deposits, edi_links, edi_release, edi_inbox
from cryptography.fernet import Fernet, InvalidToken
from flask import request, abort
from x12 import ValidationError, parse, check, guide_check
from coding import catalog, audit

PATHS = {
    "270": "/change/medicalnetwork/eligibility/v3/raw-x12",
    "276": "/change/medicalnetwork/claimstatus/v2/raw-x12",
    "837P": "/change/medicalnetwork/professionalclaims/v3/raw-x12-submission",
    "837I": "/change/medicalnetwork/institutionalclaims/v1/raw-x12-submission",
    "837D": "/dental-claims/raw-x12-submission",
}
BASE = "https://healthcare.us.stedi.com/2024-04-01"
env = os.getenv


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def seal(value):
    return Fernet(os.environ["EDI_FILE_KEY"].encode()).encrypt(value.encode()).decode()


def read(value):
    return Fernet(os.environ["EDI_FILE_KEY"].encode()).decrypt(value.encode()).decode()


def init(q):
    import assurance

    assurance.init(q)
    edi_links.init(q)
    edi_deposits.init(q)
    edi_inbox.init(q)
    q("""CREATE TABLE IF NOT EXISTS edi_files(
        tenant TEXT, id TEXT, fingerprint TEXT, kind TEXT, state TEXT, author TEXT,
        route TEXT, payload TEXT, receipt TEXT, updated BIGINT,
        PRIMARY KEY(tenant,id), UNIQUE(tenant,fingerprint))""")
    q("""CREATE TABLE IF NOT EXISTS edi_log(
        tenant TEXT, id TEXT, actor TEXT, action TEXT, at BIGINT)""")
    q("""CREATE TABLE IF NOT EXISTS edi_claims(
        tenant TEXT, control TEXT, id TEXT, PRIMARY KEY(tenant,control))""")


def log(q, tenant, uid, actor, action):
    q(
        "INSERT INTO edi_log VALUES(?,?,?,?,?)",
        (tenant, uid, actor, action, int(time.time())),
    )


def route():
    return sha(
        json.dumps(
            [
                env("EDI_" + k)
                for k in (
                    "TENANT",
                    "PAYER",
                    "SENDER",
                    "RECEIVER",
                    "PROVIDER",
                    "URL",
                    "VALIDATOR",
                    "GUIDES",
                    "CATALOG_SHA",
                    "USAGE",
                    "ENROLLMENT",
                    "RULESET",
                    "PARTNERSHIP",
                    "DOWNLOAD_HOSTS",
                    "POLL",
                    "BANK_PUBLIC",
                    "BILLING_NPI",
                    "STEDI_ID",
                    "ENROLLMENT_IDS",
                )
            ]
        )
    )


def inspect(raw, outbound):
    isa, tx, comp = parse(raw)
    check(len(tx) == 1, "Stage one transaction per file")
    kind, body = tx[0]
    parties = [os.environ["EDI_SENDER"], os.environ["EDI_RECEIVER"]]
    check(
        [isa[6].strip(), isa[8].strip()] == (parties if outbound else parties[::-1]),
        "Unexpected interchange partners",
    )
    check(isa[15] == env("EDI_USAGE", "T"), "Wrong environment")
    if isa[15] == "P":
        edi_release.verify(route())
    errors = []
    if outbound:
        check(kind in set(PATHS) | {"278", "820", "834"}, "Inbound only")
        check(kind in env("EDI_GUIDES", "").split(","), "Route not enrolled")
        check(
            env("EDI_PROVIDER") in ("partner", "stedi")
            and (env("EDI_PROVIDER") != "stedi" or kind in PATHS),
            "Unsupported route",
        )
        payer = os.environ["EDI_PAYER"]
        if kind == "278":
            from clinical_links import detail

            detail(raw, "out")
        if kind in PATHS:
            check(
                payer
                and {r[9] for r in body if r[:2] == ["NM1", "PR"] and len(r) > 9}
                == {payer},
                "Check payer ID",
            )
        if kind.startswith("837"):
            check(sum(r[0] == "CLM" for r in body) == 1, "Send one claim per file")
            codes = catalog(os.environ["EDI_CATALOG"], os.environ["EDI_CATALOG_SHA"])
            errors.extend(audit(kind, body, comp, codes, payer))
    else:
        check(kind in {"271", "277", "277CA", "278", "835", "999"}, "Outbound only")
    if kind in (
        "837P",
        "837I",
        "835",
        "834",
        "820",
        "999",
        "277CA",
        "277",
    ) and not guide_check(raw):
        errors.append("Guide review required")
    check(not errors, ", ".join(errors))
    return kind, body, sha("|".join(isa[i] for i in (6, 8, 13, 15)))


def post(url, key, data, uid):
    parsed = urlsplit(url)
    check(parsed.scheme == "https" and parsed.hostname and not parsed.username and key)
    with requests.post(
        url,
        json=data,
        headers={"Authorization": key, "Idempotency-Key": uid},
        timeout=(5, 45),
        allow_redirects=False,
        stream=True,
    ) as r:
        check(200 <= r.status_code < 300)
        buf = bytearray()
        for chunk in r.iter_content(65536):
            buf.extend(chunk)
            check(len(buf) <= 2500000)
        obj = json.loads(buf)
        check(isinstance(obj, dict))
        return obj


def transmit(uid, kind, raw, pin):
    check(route() == pin and env("EDI_ENABLED") == "1" and env("EDI_ENROLLMENT"))
    if env("EDI_USAGE", "T") == "P":
        check(env("EDI_LIVE") == "authorized")
    actual, body, _ = inspect(raw, True)
    check(actual == kind)
    payer = os.environ["EDI_PAYER"]
    target = env("EDI_PROVIDER")
    if target == "stedi" and env("EDI_USAGE") == "P":
        import enrollment

        enrollment.verify(kind, body)
    url = BASE + PATHS[kind] if target == "stedi" else os.environ["EDI_URL"]
    key = os.environ["EDI_KEY"]
    proof = post(
        os.environ["EDI_VALIDATOR"],
        os.environ["EDI_VALIDATOR_KEY"],
        dict(x12=raw, kind=kind, payer=payer, sha256=sha(raw)),
        uid,
    )
    check(
        proof.get("valid") is True
        and proof.get("sha256") == sha(raw)
        and proof.get("payer") == payer
        and proof.get("kind") == kind
        and proof.get("ruleset")
    )
    if env("EDI_USAGE") == "P":
        check(
            proof["ruleset"] == env("EDI_RULESET")
            and proof.get("companionGuide") is True
        )
        if kind.startswith("837"):
            check(
                all(
                    proof.get(k) is True
                    for k in (
                        "ncci",
                        "medicalNecessity",
                        "payerEdits",
                        "specialtyReview",
                    )
                )
            )
    try:
        data = {"x12": raw}
        if target == "partner":
            data.update(id=uid, payer=payer, kind=kind)
        result = post(url, key, data, uid)
        state = "review"
        if result.get("errors") or result.get("failure") or result.get("errorResponse"):
            return state, result
        if target == "partner":
            if (
                result.get("id") == uid
                and result.get("payer") == payer
                and result.get("receipt")
            ):
                state = "receipt"
        elif kind.startswith("837"):
            control = next(r[1] for r in body if r[0] == "CLM")
            ref = result.get("claimReference") or {}
            if (
                ref.get("patientControlNumber") == control
                and ref.get("correlationId")
                and result.get("tradingPartnerServiceId") == payer
            ):
                state = "receipt"
        else:
            _, replies, _ = parse(result.get("x12"))
            if (
                len(replies) == 1
                and replies[0][0] == {"270": "271", "276": "277"}[kind]
                and result.get("tradingPartnerServiceId") == payer
                and {r[2] for r in body if r[0] == "TRN"}
                & {r[2] for r in replies[0][1] if r[0] == "TRN"}
            ):
                state = "response"
        return state, result
    except Exception:
        return "uncertain", {}


def work(db):
    tenant = env("EDI_TENANT")
    if not tenant or env("EDI_ENABLED") != "1":
        return
    with db() as q:
        import assurance

        if env("EDI_USAGE") == "P":
            import autonomy

            try:
                autonomy.edi_gate(q, tenant)
            except ValueError:
                return
        if assurance.paused(q, tenant):
            return
        row = q(
            """SELECT id,kind,payload,route FROM edi_files
            WHERE tenant=? AND state='queued' ORDER BY updated,id LIMIT 1""",
            (tenant,),
        ).fetchone()
        if not row:
            return
        uid, kind, payload, pin = row
        if not q(
            """UPDATE edi_files SET state='sending',updated=?
            WHERE tenant=? AND id=? AND state='queued'""",
            (int(time.time()), tenant, uid),
        ).rowcount:
            return
        log(q, tenant, uid, "worker", "sending")
    try:
        state, result = transmit(uid, kind, read(payload), pin)
    except Exception:
        state, result = "blocked", {}
    with db() as q:
        if q(
            """UPDATE edi_files SET state=?,receipt=?,updated=?
            WHERE tenant=? AND id=? AND state='sending'""",
            (state, seal(json.dumps(result)), int(time.time()), tenant, uid),
        ).rowcount:
            log(q, tenant, uid, "worker", state)


def install(app, db, identity, billing, issuer):
    @app.route("/edi", methods=["GET", "POST"])
    def desk():
        tenant, actor, roles = identity()
        if (
            not issuer
            or tenant != env("EDI_TENANT")
            or not set(roles).intersection({"edi_operator", "edi_reviewer"})
        ):
            abort(403)
        if request.method == "GET":
            with db() as q:
                rows = q(
                    """SELECT id,kind,state,updated FROM edi_files
                    WHERE tenant=? ORDER BY updated DESC,id LIMIT 200""",
                    (tenant,),
                ).fetchall()
                states = dict(
                    q(
                        "SELECT uid,state FROM edi_eras WHERE tenant=? AND scope=? AND uid IN (SELECT id FROM edi_files WHERE tenant=? ORDER BY updated DESC,id LIMIT 200)",
                        (tenant, edi_links.scope(), tenant),
                    ).fetchall()
                )
                credits = dict(
                    q(
                        "SELECT state,COUNT(*) FROM edi_credits WHERE tenant=? AND scope=? GROUP BY state",
                        (tenant, edi_links.scope()),
                    ).fetchall()
                )
                return {
                    "signed": bool(env("EDI_BANK_PUBLIC")),
                    "credits": credits,
                    "files": [
                        dict(
                            zip(("id", "kind", "state", "updated"), r),
                            bank=states.get(r[0]),
                        )
                        for r in rows
                    ],
                }
        if not request.is_json or not isinstance(request.json, dict):
            abort(400)
        p = request.json
        action = p.get("action")
        if action not in (
            "stage",
            "receive",
            "approve",
            "download",
            "reconcile",
            "cancel",
            "match_bank",
            "bank_batch",
        ):
            abort(400)
        if (
            action in ("approve", "reconcile", "cancel", "match_bank", "bank_batch")
            and "edi_reviewer" not in roles
        ):
            abort(403)
        if action in ("stage", "receive") and "edi_operator" not in roles:
            abort(403)
        try:
            with db() as q:
                if action == "bank_batch":
                    if env("EDI_USAGE") == "P":
                        edi_release.verify(route())
                    proof, count = edi_deposits.ingest(q, tenant, p)
                    log(q, tenant, proof, actor, "bank_batch")
                    return {"inserted": count}
                if action in ("stage", "approve") and not billing.valid(q, tenant):
                    abort(402)
                if action in ("stage", "receive"):
                    raw = p["x12"]
                    outbound = action == "stage"
                    kind, body, fp = inspect(raw, outbound)
                    uid = uuid.uuid4().hex
                    state = "pending" if outbound else "received"
                    check(
                        q(
                            """INSERT INTO edi_files VALUES(?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(tenant,fingerprint) DO NOTHING""",
                            (
                                tenant,
                                uid,
                                fp,
                                kind,
                                state,
                                actor,
                                route(),
                                seal(raw),
                                "",
                                int(time.time()),
                            ),
                        ).rowcount,
                        "Duplicate interchange",
                    )
                    edi_links.index(q, tenant, uid, raw, outbound)
                    if kind == "835":
                        edi_deposits.register(q, tenant, uid, raw)
                    if outbound and kind.startswith("837"):
                        claim = next(r for r in body if r[0] == "CLM")
                        key = sha(
                            json.dumps(
                                [
                                    env("EDI_PAYER"),
                                    claim[1],
                                    claim[5],
                                    env("EDI_USAGE", "T"),
                                ]
                            )
                        )
                        check(
                            q(
                                """INSERT INTO edi_claims VALUES(?,?,?)
                            ON CONFLICT(tenant,control) DO NOTHING""",
                                (tenant, key, uid),
                            ).rowcount,
                            "Claim already staged",
                        )
                else:
                    uid = p["id"]
                    check(isinstance(uid, str))
                    row = q(
                        """SELECT author,state,route,payload,receipt,updated FROM edi_files
                        WHERE tenant=? AND id=?""",
                        (tenant, uid),
                    ).fetchone()
                    if not row:
                        abort(404)
                    author, old, pin, payload, receipt, updated = row
                    if action == "download":
                        log(q, tenant, uid, actor, "download")
                        raw = read(payload)
                        review = {
                            "x12": raw,
                            "reply": json.loads(read(receipt)) if receipt else None,
                            "links": edi_links.links(q, tenant, uid),
                        }
                        if (
                            old in ("received", "imported")
                            and parse(raw)[1][0][0] == "835"
                        ):
                            try:
                                review["statement"] = edi_links.statement(raw)[0]
                            except (ValueError, IndexError):
                                review["statement"] = {"exceptions": ["manual review"]}
                        return review, 200, {"Cache-Control": "no-store"}
                    check(author != actor, "Independent review required")
                    if action == "match_bank":
                        check(
                            not env("EDI_BANK_PUBLIC"), "Signed bank evidence required"
                        )
                        check(old == "received" and pin == route())
                        if env("EDI_USAGE") == "P":
                            edi_release.verify(pin)
                        result = edi_links.match_bank(
                            q, tenant, uid, actor, read(payload), p
                        )
                        log(q, tenant, uid, actor, "deposit_matched")
                        return result, 200, {"Cache-Control": "no-store"}
                    if action == "approve":
                        if env("EDI_USAGE") == "P":
                            import autonomy

                            autonomy.edi_gate(q, tenant)
                        check(
                            old == "pending"
                            and pin == route()
                            and env("EDI_ENABLED") == "1"
                        )
                        state = "queued"
                    elif action == "cancel":
                        check(old in ("pending", "blocked", "queued"))
                        state = "cancelled"
                    else:
                        check(
                            old in ("uncertain", "review")
                            or (old == "sending" and updated < time.time() - 1800)
                        )
                        check(
                            isinstance(p["ticket"], str)
                            and 4 <= len(p["ticket"].strip()) <= 100
                        )
                        state = p["outcome"]
                        check(state in ("confirmed", "not_received"))
                        log(q, tenant, uid, actor, "evidence-" + sha(p["ticket"]))
                    check(
                        q(
                            """UPDATE edi_files SET state=?,updated=?
                        WHERE tenant=? AND id=? AND state=?""",
                            (state, int(time.time()), tenant, uid, old),
                        ).rowcount,
                        "Refresh file state",
                    )
                    if state in ("cancelled", "not_received"):
                        q(
                            "DELETE FROM edi_claims WHERE tenant=? AND id=?",
                            (tenant, uid),
                        )
                log(q, tenant, uid, actor, state)
                return {"id": uid, "state": state}
        except ValidationError as exc:
            return {"error": str(exc)}, 422
        except (
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            OSError,
            InvalidToken,
            ArithmeticError,
            AttributeError,
        ):
            return {
                "error": "Check envelope, catalog, guide, duplicate controls, route or review state"
            }, 422


def remit(q, tenant, actor, uid):
    check(
        tenant == env("EDI_TENANT")
        and env("EDI_USAGE") == "P"
        and env("EDI_LIVE") == "authorized",
        "Live remittance route required",
    )
    row = q(
        """SELECT payload FROM edi_files WHERE tenant=? AND id=? AND kind='835'
        AND state='received' AND route=?""",
        (tenant, uid, route()),
    ).fetchone()
    check(row, "Choose a received 835")
    if env("EDI_BANK_PUBLIC"):
        edi_deposits.lock(q, tenant)
        check(
            q(
                "SELECT uid FROM edi_eras WHERE tenant=? AND uid=? AND state='matched'",
                (tenant, uid),
            ).fetchone(),
            "Bank review required",
        )
    edi_release.verify(route())
    check(
        q(
            "SELECT uid FROM edi_bank WHERE tenant=? AND scope=? AND uid=?",
            (tenant, edi_links.scope(), uid),
        ).fetchone(),
        "Independent bank match required",
    )
    raw = read(row[0])
    _, tx, _ = parse(raw)
    check(raw[3] == "*" and raw[105] == "~", "Review nonstandard separators separately")
    check(
        q(
            """UPDATE edi_files SET state='imported' WHERE tenant=? AND id=?
        AND state='received'""",
            (tenant, uid),
        ).rowcount,
        "Remittance already imported",
    )
    log(q, tenant, uid, actor, "imported")
    return {"id": uid, "edi": "".join("*".join(r) + "~" for r in tx[0][1])}
