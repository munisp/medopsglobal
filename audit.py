"""Atomic, hash-chained and keyed audit records for mutations and access events."""

import base64, contextvars, datetime as dt, hashlib, hmac, json, os, time, uuid

_request_id = contextvars.ContextVar("medops_audit_request_id", default="")
SECRET_MARKERS = ("token", "secret", "password", "authorization", "cookie", "private_key")


def enabled():
    return bool(os.getenv("AUDIT_SIGNING_KEY"))


def request_id(value=None):
    if value is not None:
        _request_id.set(value)
    return _request_id.get()


def key():
    raw = os.environ["AUDIT_SIGNING_KEY"]
    try:
        value = base64.b64decode(raw, validate=True)
    except Exception:
        value = raw.encode()
    if len(value) < 32:
        raise ValueError("Audit signing key must contain at least 32 bytes")
    return value


def clean(value, depth=0):
    if depth > 8:
        return "<depth-limited>"
    if isinstance(value, dict):
        return {
            str(k): "<redacted>" if any(x in str(k).lower() for x in SECRET_MARKERS) else clean(v, depth + 1)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [clean(v, depth + 1) for v in value[:1000]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def changes(before, after):
    if before is None:
        return []
    output = []
    keys = set(before) | set(after)
    for name in sorted(keys):
        if name == "items":
            old = {x.get("id"): x for x in before.get(name, [])}
            new = {x.get("id"): x for x in after.get(name, [])}
            for ident in sorted(set(old) | set(new), key=str):
                if old.get(ident) != new.get(ident):
                    output.append({"path": "items/" + str(ident), "before": clean(old.get(ident)), "after": clean(new.get(ident))})
        elif before.get(name) != after.get(name):
            output.append({"path": name, "before": clean(before.get(name)), "after": clean(after.get(name))})
    encoded = canonical(output)
    if len(encoded) > 512000:
        return [{"path": "workspace", "truncated": True, "digest": hashlib.sha256(encoded.encode()).hexdigest()}]
    return output


def record(q, tenant, actor, action, subject="", rev=None, before=None, after=None, metadata=None, dsn=False):
    if not enabled():
        return None
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")
    q("INSERT INTO audit_heads VALUES(?,0,?) ON CONFLICT DO NOTHING", (tenant, "0" * 64))
    row = q(
        "SELECT seq,head FROM audit_heads WHERE tenant=?" + (" FOR UPDATE" if dsn else ""),
        (tenant,),
    ).fetchone()
    seq, previous = row[0] + 1, row[1]
    body = {
        "event_id": uuid.uuid4().hex,
        "tenant": tenant,
        "seq": seq,
        "actor": actor,
        "action": action,
        "subject": subject or "",
        "rev": rev,
        "at": now,
        "request_id": request_id(),
        "previous": previous,
        "changes": changes(before, after) if before is not None else [],
        "metadata": clean(metadata or {}),
    }
    digest = hashlib.sha256((previous + canonical(body)).encode()).hexdigest()
    signature = hmac.new(key(), (digest + canonical(body)).encode(), hashlib.sha256).hexdigest()
    q(
        "INSERT INTO audit_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            body["event_id"], tenant, seq, actor, action, subject or "", rev, now,
            request_id(), previous, digest, signature, canonical(body["changes"]), canonical(body["metadata"]),
        ),
    )
    q("UPDATE audit_heads SET seq=?,head=? WHERE tenant=?", (seq, digest, tenant))
    return digest


def verify(q, tenant):
    previous = "0" * 64
    rows = q(
        "SELECT event_id,seq,actor,action,subject,rev,at,request_id,previous,event_hash,signature,changes,metadata "
        "FROM audit_events WHERE tenant=? ORDER BY seq", (tenant,)
    ).fetchall()
    for expected, row in enumerate(rows, 1):
        body = {
            "event_id": row[0], "tenant": tenant, "seq": row[1], "actor": row[2],
            "action": row[3], "subject": row[4], "rev": row[5], "at": row[6],
            "request_id": row[7], "previous": row[8], "changes": json.loads(row[11]),
            "metadata": json.loads(row[12]),
        }
        if row[1] != expected or row[8] != previous:
            return False
        digest = hashlib.sha256((previous + canonical(body)).encode()).hexdigest()
        signature = hmac.new(key(), (digest + canonical(body)).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(row[9], digest) or not hmac.compare_digest(row[10], signature):
            return False
        previous = digest
    head = q("SELECT seq,head FROM audit_heads WHERE tenant=?", (tenant,)).fetchone()
    return not rows and not head or bool(head and head[0] == len(rows) and head[1] == previous)


def install(app, db, identity):
    skip = {"/ready", "/health", "/metrics", "/login", "/callback", "/events/stripe"}

    @app.after_request
    def access_event(response):
        path = __import__("flask").request.path
        method = __import__("flask").request.method
        if not enabled() or path in skip or (path in ("/api", "/mobile/tasks") and method == "POST"):
            return response
        if not path.startswith(("/api", "/mobile", "/finance", "/billing", "/integration", "/command", "/revenue", "/population", "/agents", "/evidence", "/decision", "/simulation", "/interop", "/logout", "/retention", "/audit")):
            return response
        try:
            tenant, actor, _ = identity()
        except Exception:
            return response
        try:
            with db() as q:
                record(q, tenant, actor, "http.read" if method in ("GET", "HEAD") else "http.command", path, metadata={"method": method, "status": response.status_code}, dsn=bool(os.getenv("DATABASE_URL")))
        except Exception:
            if os.getenv("MODE") == "deployed":
                return {"error": "Audit recording unavailable"}, 503
        return response


if __name__ == "__main__":
    import sys
    from main import db
    tenant = sys.argv[1]
    with db() as q:
        print(json.dumps({"tenant": tenant, "verified": verify(q, tenant)}))
