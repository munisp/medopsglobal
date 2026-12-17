"""Tenant-approved retention and legal holds. Audit history is never deleted here."""

import os, time

LIMITS = {"command_keys": (30, 3650), "events": (30, 3650), "observed": (7, 3650)}


def set_policy(q, tenant, actor, kind, days, legal_hold=False):
    if kind not in LIMITS or type(days) is not int:
        raise ValueError("Unsupported retention policy")
    minimum, maximum = LIMITS[kind]
    if not minimum <= days <= maximum:
        raise ValueError("Retention period outside approved bounds")
    q(
        "INSERT INTO retention_policies VALUES(?,?,?,?,?,?) ON CONFLICT(tenant,kind) DO UPDATE SET "
        "days=excluded.days,legal_hold=excluded.legal_hold,actor=excluded.actor,updated=excluded.updated",
        (tenant, kind, days, int(bool(legal_hold)), actor, int(time.time())),
    )


def policies(q, tenant):
    return [
        {"kind": kind, "days": days, "legal_hold": bool(hold), "actor": actor, "updated": updated}
        for kind, days, hold, actor, updated in q(
            "SELECT kind,days,legal_hold,actor,updated FROM retention_policies WHERE tenant=? ORDER BY kind",
            (tenant,),
        ).fetchall()
    ]


def candidates(q, tenant, kind, cutoff):
    if kind == "command_keys":
        return q("SELECT count(*) FROM command_keys WHERE tenant=? AND created<?", (tenant, cutoff)).fetchone()[0]
    if kind == "events":
        return q(
            "SELECT count(*) FROM events e WHERE tenant=? AND created<? AND sent=1 AND NOT EXISTS "
            "(SELECT 1 FROM fanout f WHERE f.tenant=e.tenant AND f.source=e.id AND f.state!='sent')",
            (tenant, cutoff),
        ).fetchone()[0]
    if kind == "observed":
        return q("SELECT count(*) FROM observed WHERE tenant=? AND stamp<?", (tenant, cutoff)).fetchone()[0]
    raise ValueError("Unsupported retention policy")


def enforce(db, now=None):
    now = now or int(time.time())
    removed = {}
    with db() as q:
        rows = q("SELECT tenant,kind,days,legal_hold FROM retention_policies").fetchall()
    for tenant, kind, days, hold in rows:
        if hold or kind not in LIMITS:
            continue
        cutoff = now - days * 86400
        with db() as q:
            if kind == "command_keys":
                result = q("DELETE FROM command_keys WHERE tenant=? AND created<?", (tenant, cutoff))
            elif kind == "events":
                result = q(
                    "DELETE FROM events WHERE tenant=? AND created<? AND sent=1 AND NOT EXISTS "
                    "(SELECT 1 FROM fanout f WHERE f.tenant=events.tenant AND f.source=events.id AND f.state!='sent')",
                    (tenant, cutoff),
                )
            else:
                result = q("DELETE FROM observed WHERE tenant=? AND stamp<?", (tenant, cutoff))
            removed[tenant + ":" + kind] = result.rowcount
        with db() as q:
            q("DELETE FROM logins WHERE expires<=?", (now,))
            q("DELETE FROM push_devices WHERE expires<=?", (now,))
    return removed


def install(app, db, identity):
    from flask import request, abort
    import audit

    @app.get("/retention")
    def view():
        tenant, actor, roles = identity()
        if "admin" not in roles:
            abort(403)
        with db() as q:
            result = policies(q, tenant)
            for policy in result:
                cutoff = int(time.time()) - policy["days"] * 86400
                policy["candidates"] = candidates(q, tenant, policy["kind"], cutoff)
            return {"policies": result, "audit": "immutable; export and destruction require external approval"}

    @app.post("/retention")
    def update():
        tenant, actor, roles = identity()
        if not {"admin", "operations_reviewer"} <= set(roles):
            abort(403)
        data = request.get_json(silent=True) or {}
        if not isinstance(data.get("ticket"), str) or not 3 <= len(data["ticket"]) <= 150:
            abort(400)
        try:
            with db() as q:
                set_policy(q, tenant, actor, data.get("kind"), data.get("days"), data.get("legal_hold") is True)
                audit.record(q, tenant, actor, "retention.policy", data.get("kind", ""), metadata={"ticket": data["ticket"], "days": data.get("days"), "legal_hold": data.get("legal_hold") is True}, dsn=bool(os.getenv("DATABASE_URL")))
            return {"saved": True}
        except (ValueError, TypeError):
            return {"error": "Invalid retention policy"}, 422
