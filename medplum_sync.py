"""Tenant-scoped transfer journal, controlled MedOps projections and durable work loop."""

import datetime as dt, json, os, time
from pathlib import Path
from flask import abort, jsonify, request
from cms_v28 import digest
from common import require, cents, text, date
from medplum_client import Client, rid, Retry
from medplum_bridge import Bridge, SUPPORTED, PURPOSES
import domain


def today():
    return dt.datetime.now(dt.timezone.utc).date()


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS fhir_jobs(tenant TEXT,id TEXT,rev INTEGER,phase TEXT,due BIGINT,body TEXT,PRIMARY KEY(tenant,id))"
    )
    q("CREATE INDEX IF NOT EXISTS fhir_due ON fhir_jobs(tenant,phase,due)")
    q(
        "CREATE TABLE IF NOT EXISTS fhir_audit(tenant TEXT,id TEXT,rev INTEGER,at_time BIGINT,actor TEXT,phase TEXT,fingerprint TEXT,PRIMARY KEY(tenant,id,rev))"
    )


def profile():
    if not os.getenv("MEDOPS_INTEROP_CONFIG"):
        return None
    cfg = json.loads(Path(os.environ["MEDOPS_INTEROP_CONFIG"]).read_bytes())
    require(digest(cfg) == os.environ["MEDOPS_INTEROP_DIGEST"])
    require(type(cfg["types"]) is list and type(cfg.get("interval", 900)) is int)
    require(cfg["tenant"] and rid(cfg["route"]) and type(cfg["writeback"]) is bool)
    require(
        date(cfg, "expires") >= today()
        and {"Patient", "ExplanationOfBenefit"} <= set(cfg["types"]) <= SUPPORTED
    )
    require(rid(cfg["project"]) and cfg["source"]["base"] != cfg["target"]["base"])
    require(300 <= cfg.get("interval", 900) <= 86400)
    if cfg["writeback"]:
        require("Task" in cfg["types"])
    return cfg


def connect(cfg):
    def client(side):
        conf = cfg[side]
        key = os.getenv("MEDOPS_EHR_PRIVATE_KEY") if side == "source" else None
        return Client(
            conf["base"],
            conf["token_url"],
            conf["client"],
            None if key else os.environ["MEDOPS_" + side.upper() + "_SECRET"],
            private_key=key,
            kid=conf.get("kid"),
            scope=conf.get("scope", ""),
        )

    return Bridge(
        client("source"),
        client("target"),
        digest([cfg["tenant"], cfg["route"], cfg["source"]["base"]]),
        cfg["project"],
        cfg["source"].get("project"),
    )


def save(q, s, actor, phase, delay=0):
    old = s["rev"]
    s.update(rev=old + 1, phase=phase, updated=int(time.time()))
    s["audit"] = digest([s, actor])
    record = (
        s["rev"],
        phase,
        s["updated"] + delay,
        json.dumps(s, allow_nan=False),
        s["tenant"],
        s["id"],
    )
    result = (
        q(
            "UPDATE fhir_jobs SET rev=?,phase=?,due=?,body=? WHERE tenant=? AND id=? AND rev=?",
            (*record, old),
        )
        if old
        else q(
            "INSERT INTO fhir_jobs(rev,phase,due,body,tenant,id) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            record,
        )
    )
    if result.rowcount != 1:
        raise Conflict()
    q(
        "INSERT INTO fhir_audit VALUES(?,?,?,?,?,?,?)",
        (s["tenant"], s["id"], s["rev"], s["updated"], actor, phase, s["audit"]),
    )


class Conflict(Exception):
    pass


def draft(cfg, p, actor):
    patient, eob = rid(p["patient"]), rid(p["eob"])
    selection = [
        dict(type="Patient", id=patient),
        dict(type="ExplanationOfBenefit", id=eob),
    ]
    require(
        isinstance(p.get("additional", []), list) and len(p.get("additional", [])) <= 28
    )
    for r in p.get("additional", []):
        require(
            r["type"] in set(cfg["types"]) - {"Patient", "ExplanationOfBenefit", "Task"}
        )
        item = dict(type=r["type"], id=rid(r["id"]))
        require(item not in selection)
        selection.append(item)
    until = date(p, "expires")
    require(
        today() <= until <= date(cfg, "expires")
        and until <= today() + dt.timedelta(days=90)
    )
    require(
        p["reason"] in domain.steps
        and date(p, "due") >= today()
        and cents(p, "amount") > 0
    )
    require(p["purpose"] in PURPOSES and cfg["writeback"] or p["purpose"] == "read")
    return dict(
        id=digest([cfg["tenant"], cfg["route"], eob]),
        tenant=cfg["tenant"],
        config=digest(cfg),
        rev=0,
        requester=actor,
        patient=patient,
        eob=eob,
        selection=selection,
        consent=rid(p["consent"]),
        expires=str(until),
        purpose=p["purpose"],
        attempts=0,
        fields=dict(
            owner=text(p, "owner", 60),
            amount=p["amount"],
            reason=p["reason"],
            due=p["due"],
        ),
    )


def transition(s, op, actor, cfg):
    phase = s["phase"]
    if op == "revoke":
        require(phase != "Revoked")
        return "Revoked"
    require(s["config"] == digest(cfg) and date(s, "expires") >= today())
    if op == "approve":
        require(phase == "Review" and actor != s["requester"])
        s["reviewer"] = actor
        return "Queued"
    if op == "send":
        require(
            phase == "Imported"
            and cfg["writeback"]
            and s["purpose"] in PURPOSES
            and actor == s["reviewer"]
        )
        s["write_reviewed"] = True
        return "Queued"
    if op == "refresh":
        require(phase in ("Imported", "Waiting", "Completed"))
        return "Queued"
    if op == "retry":
        require(phase == "Held" and actor == s["reviewer"])
        s["attempts"] = 0
        return "Queued"
    raise ValueError("Invalid action")


def install(app, db, identity, products, live, settings=profile):
    @app.route("/interoperability", methods=["GET", "POST"])
    def interop():
        tenant, actor, roles = identity()
        if "admin" not in roles or "Revenue" not in products(tenant):
            abort(403)
        try:
            cfg = settings()
            if not cfg or tenant != cfg["tenant"]:
                if request.method == "GET":
                    return jsonify(enabled=False)
                abort(403)
            if live and not set(roles) & {"interop_operator", "interop_reviewer"}:
                abort(403)
            with db() as q:
                if request.method == "GET":
                    page = int(request.args.get("page", "0"))
                    require(0 <= page <= 1000000)
                    jobs = q(
                        "SELECT body FROM fhir_jobs WHERE tenant=? ORDER BY id LIMIT 101 OFFSET ?",
                        (tenant, page * 100),
                    ).fetchall()
                    return jsonify(
                        enabled=True,
                        route=cfg["route"],
                        types=cfg["types"],
                        writeback=cfg["writeback"],
                        more=len(jobs) > 100,
                        jobs=[json.loads(j[0]) for j in jobs[:100]],
                        actor=actor,
                        reviewer=not live or "interop_reviewer" in roles,
                        operator=not live or "interop_operator" in roles,
                    )
                p = request.get_json()
                op = p["action"]
                if op == "request":
                    if live and "interop_operator" not in roles:
                        abort(403)
                    s = draft(cfg, p, actor)
                    state = "Review"
                else:
                    if (
                        live
                        and op not in ("refresh", "revoke")
                        and "interop_reviewer" not in roles
                    ):
                        abort(403)
                    row = q(
                        "SELECT body FROM fhir_jobs WHERE tenant=? AND id=?",
                        (tenant, rid(p["id"])),
                    ).fetchone()
                    if not row:
                        abort(404)
                    s = json.loads(row[0])
                    if s["rev"] != p["rev"]:
                        raise Conflict()
                    state = transition(s, op, actor, cfg)
                save(q, s, actor, state)
                return jsonify(s)
        except Conflict:
            abort(409)
        except (
            OSError,
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            ArithmeticError,
        ):
            abort(422)


def project_claim(space, action, p, t):
    # Only called by the internal worker. Never use a FHIR value as a settled payment.
    if action == "interop_import":
        domain.apply(space, "fhir", dict(p["fields"], resource=json.dumps(p["eob"])), t)
        row = space["items"][-1]
        row["interop"] = dict(transfer=p["transfer"], snapshot=p["snapshot"])
        row["notes"].append(
            "Imported from Medplum • amounts require independent review"
        )
    else:
        row = next(
            x
            for x in space["items"]
            if x.get("interop", {}).get("transfer") == p["transfer"]
        )
        row["interop"].update(snapshot=p["snapshot"], status=p["status"])
        row["notes"].append(
            "EHR task status • " + p["status"]
            if p["status"]
            else "Updated Medplum snapshot"
        )
    return row["id"]


def once(db, change, products, cfg, bridge, settings=None):
    tenant = cfg["tenant"]
    if "Revenue" not in products(tenant):
        return False
    with db() as q:
        row = q(
            "SELECT body FROM fhir_jobs WHERE tenant=? AND phase IN ('Queued','Running','Waiting','Imported') AND due<=? ORDER BY due,id LIMIT 1",
            (tenant, int(time.time())),
        ).fetchone()
        if not row:
            return False
        s = json.loads(row[0])
        save(q, s, "worker", "Running", 180)

    def active():
        with db() as q:
            rev = q(
                "SELECT rev FROM fhir_jobs WHERE tenant=? AND id=?", (tenant, s["id"])
            ).fetchone()
        if settings:
            require(settings() == cfg)
        require("Revenue" in products(tenant))
        if rev[0] != s["rev"]:
            raise Conflict()
        require(
            s.get("reviewer")
            and s["config"] == digest(cfg)
            and today() <= date(s, "expires") <= date(cfg, "expires")
        )

    delay = 0
    try:
        active()
        if s.get("write_reviewed"):
            require(cfg["writeback"] and s["purpose"] in PURPOSES)
            result = bridge.outbound(s, s.get("task"), active)
            s.update(task=result["task"], status=result["status"])
            s["versions"].update(result["snapshot"]["versions"])
            state = (
                "Completed"
                if s["status"] == "completed"
                else (
                    "Exception"
                    if s["status"]
                    in ("failed", "rejected", "cancelled", "entered-in-error")
                    else "Waiting"
                )
            )
            delay = 60
        else:
            snapshot, rows = bridge.sync(s["selection"], active)
            eob = rows[1]
            s["versions"] = snapshot["versions"]
            state = "Imported"
            delay = cfg.get("interval", 900)
        active()
        summary = digest(s["versions"])
        if not s.get("claim"):
            insurer = eob["insurer"]
            label = insurer.get("display") or insurer.get("reference", "")
            require(isinstance(label, str) and 0 < len(label) <= 250)
            payload = dict(
                transfer=s["id"],
                fields=s["fields"],
                snapshot=summary,
                eob=dict(
                    resourceType="ExplanationOfBenefit",
                    id=s["eob"],
                    status="active",
                    insurer=dict(display=label),
                ),
            )
            space, _ = change(
                tenant,
                "medplum",
                "interop_import",
                payload,
                key="fhir-" + s["id"],
                internal=True,
            )
            s["claim"] = next(
                r["id"]
                for r in space["items"]
                if r.get("interop", {}).get("transfer") == s["id"]
            )
        elif summary != s["snapshot"]:
            payload = dict(transfer=s["id"], snapshot=summary, status=s.get("status"))
            change(
                tenant,
                "medplum",
                "interop_status",
                payload,
                key=digest(payload),
                internal=True,
            )
        s.update(snapshot=summary, attempts=0)
        s.pop("issue", None)
    except Retry:
        s["attempts"] += 1
        state = "Queued" if s["attempts"] < 5 else "Held"
        delay = min(900, 5 * 2 ** s["attempts"])
        s["issue"] = "Remote request uncertain. Reconcile before retry."
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        AttributeError,
        StopIteration,
        ArithmeticError,
    ):
        state = "Held"
        s["issue"] = (
            "Check authorization, source identity, versions and resource readiness."
        )
    with db() as q:
        save(q, s, "worker", state, delay)
    return True


def worker(db, change, products):
    cfg = profile()
    require(cfg)
    bridge = connect(cfg)
    import healthcheck
    healthcheck.beat("interop")
    while True:
        try:
            require(profile() == cfg)
            if not once(db, change, products, cfg, bridge, profile):
                time.sleep(3)
            import healthcheck
            healthcheck.beat("interop")
        except Conflict:
            continue
