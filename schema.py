"""Versioned, backward-compatible persistence migrations and normalized claim storage."""

import json, os, time

CURRENT = 4
MIGRATIONS = {
    1: (
        "normalized-claims",
        """
        CREATE TABLE IF NOT EXISTS claim_records(
            tenant TEXT NOT NULL, id TEXT NOT NULL, rev BIGINT NOT NULL,
            state TEXT, owner TEXT, due TEXT, amount BIGINT, paid BIGINT,
            body TEXT NOT NULL, updated BIGINT NOT NULL, ordinal BIGINT NOT NULL,
            PRIMARY KEY(tenant,id)
        )
        """,
        "CREATE INDEX IF NOT EXISTS claim_records_queue ON claim_records(tenant,state,due)",
        "CREATE INDEX IF NOT EXISTS claim_records_owner ON claim_records(tenant,owner,state)",
    ),
    2: (
        "tamper-evident-audit",
        """
        CREATE TABLE IF NOT EXISTS audit_heads(
            tenant TEXT PRIMARY KEY, seq BIGINT NOT NULL, head TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS audit_events(
            event_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, seq BIGINT NOT NULL,
            actor TEXT NOT NULL, action TEXT NOT NULL, subject TEXT,
            rev BIGINT, at TEXT NOT NULL, request_id TEXT,
            previous TEXT NOT NULL, event_hash TEXT NOT NULL, signature TEXT NOT NULL,
            changes TEXT NOT NULL, metadata TEXT NOT NULL,
            UNIQUE(tenant,seq)
        )
        """,
        "CREATE INDEX IF NOT EXISTS audit_events_tenant ON audit_events(tenant,seq)",
        "CREATE INDEX IF NOT EXISTS audit_events_subject ON audit_events(tenant,subject,seq)",
    ),
    3: (
        "retention-policy",
        """
        CREATE TABLE IF NOT EXISTS retention_policies(
            tenant TEXT NOT NULL, kind TEXT NOT NULL, days BIGINT NOT NULL,
            legal_hold INTEGER NOT NULL DEFAULT 0, actor TEXT NOT NULL,
            updated BIGINT NOT NULL, PRIMARY KEY(tenant,kind)
        )
        """,
    ),
    4: (
        "retention-timestamps",
        "ALTER TABLE events ADD COLUMN created BIGINT DEFAULT 0",
        "ALTER TABLE command_keys ADD COLUMN created BIGINT DEFAULT 0",
    ),
}


def normalized(env=None):
    return (env or os.environ).get("STORAGE_MODE", "legacy") == "normalized"


def apply(q):
    q(
        "CREATE TABLE IF NOT EXISTS schema_migrations("
        "version BIGINT PRIMARY KEY,name TEXT NOT NULL,checksum TEXT NOT NULL,applied BIGINT NOT NULL)"
    )
    import hashlib

    existing = {
        row[0]: row[1]
        for row in q("SELECT version,checksum FROM schema_migrations").fetchall()
    }
    for version in sorted(MIGRATIONS):
        name, *statements = MIGRATIONS[version]
        checksum = hashlib.sha256(
            json.dumps([name, statements], separators=(",", ":")).encode()
        ).hexdigest()
        if version in existing:
            if existing[version] != checksum:
                raise RuntimeError("Migration checksum mismatch at version %s" % version)
            continue
        for statement in statements:
            q(statement)
        q(
            "INSERT INTO schema_migrations VALUES(?,?,?,?)",
            (version, name, checksum, int(time.time())),
        )


def current(q):
    row = q("SELECT max(version) FROM schema_migrations").fetchone()
    return bool(row and row[0] == CURRENT)


def claims(q, tenant):
    return [
        json.loads(row[0])
        for row in q(
            "SELECT body FROM claim_records WHERE tenant=? ORDER BY ordinal,id",
            (tenant,),
        ).fetchall()
    ]


def load_body(raw, rows):
    state = json.loads(raw)
    if normalized() or (not state.get("items") and rows):
        state["items"] = [json.loads(row[0]) for row in rows]
    return state


def read(q, tenant):
    row = q("SELECT rev,body FROM spaces WHERE tenant=?", (tenant,)).fetchone()
    if not row:
        return None
    rows = q("SELECT body FROM claim_records WHERE tenant=? ORDER BY ordinal,id", (tenant,)).fetchall()
    return load_body(row[1], rows), row[0]


def sync_claims(q, tenant, state, rev, now=None):
    now = now or int(time.time())
    items = state.get("items", [])
    ids = set()
    for ordinal, item in enumerate(items):
        ident = item["id"]
        ids.add(ident)
        q(
            "INSERT INTO claim_records VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(tenant,id) DO UPDATE SET rev=excluded.rev,state=excluded.state,"
            "owner=excluded.owner,due=excluded.due,amount=excluded.amount,paid=excluded.paid,"
            "body=excluded.body,updated=excluded.updated,ordinal=excluded.ordinal",
            (
                tenant,
                ident,
                rev,
                item.get("state"),
                item.get("owner"),
                item.get("due"),
                item.get("amount"),
                item.get("paid"),
                json.dumps(item, separators=(",", ":")),
                now,
                ordinal,
            ),
        )
    existing = {
        row[0]
        for row in q("SELECT id FROM claim_records WHERE tenant=?", (tenant,)).fetchall()
    }
    for ident in existing - ids:
        q("DELETE FROM claim_records WHERE tenant=? AND id=?", (tenant, ident))


def save(q, tenant, state, rev, previous):
    if normalized():
        sync_claims(q, tenant, state, rev)
        state = dict(state)
        state["items"] = []
        result = q(
            "UPDATE spaces SET rev=?,body=? WHERE tenant=? AND rev=?",
            (rev, json.dumps(state), tenant, previous),
        )
        if result.rowcount != 1:
            raise ValueError("Another update arrived. Refresh and retry.")
    else:
        q(
            "UPDATE spaces SET rev=?,body=? WHERE tenant=?",
            (rev, json.dumps(state), tenant),
        )


def backfill(q):
    apply(q)
    import datetime as dt
    for event_id, raw in q("SELECT id,body FROM events WHERE created=0").fetchall():
        try:
            stamp = int(dt.datetime.fromisoformat(json.loads(raw)["at"].replace("Z", "+00:00")).timestamp())
        except (ValueError, KeyError, TypeError):
            stamp = int(time.time())
        q("UPDATE events SET created=? WHERE id=?", (stamp, event_id))
    q("UPDATE command_keys SET created=? WHERE created=0", (int(time.time()),))
    if not normalized():
        return
    for tenant, rev, raw in q("SELECT tenant,rev,body FROM spaces").fetchall():
        state = json.loads(raw)
        sync_claims(q, tenant, state, rev)
        state = dict(state)
        state["items"] = []
        q(
            "UPDATE spaces SET body=? WHERE tenant=? AND rev=?",
            (json.dumps(state), tenant, rev),
        )
