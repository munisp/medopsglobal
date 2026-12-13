"""Opt-in generic Web Push for staff. Never include claim or tenant content."""

import time, json, uuid, os, hashlib, base64
from urllib.parse import urlsplit
from flask import request, abort
from common import require
import requests, native_push


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS push_devices(id TEXT PRIMARY KEY,tenant TEXT,actor TEXT,subscription TEXT,expires BIGINT)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS push_work(id TEXT PRIMARY KEY,device TEXT,attempts INTEGER,due BIGINT)"
    )


def validate(p):
    url = urlsplit(p["endpoint"])
    require(
        url.scheme == "https"
        and url.netloc
        in {
            "fcm.googleapis.com",
            "updates.push.services.mozilla.com",
            "web.push.apple.com",
        }
        and url.path.startswith("/")
        and len(p["endpoint"]) <= 3000
    )
    for k, n in (("auth", 16), ("p256dh", 65)):
        require(len(base64.b64decode(p["keys"][k] + "==", altchars=b"-_")) == n)
    return dict(
        endpoint=p["endpoint"], keys={k: p["keys"][k] for k in ("auth", "p256dh")}
    )


def install(app, db, staff):
    @app.post("/mobile/device")
    @app.post("/push-device")
    def push_device():
        tenant, actor, roles = staff()
        native = request.path == "/mobile/device"
        if (
            "admin" not in roles
            or (not native and not os.getenv("MEDOPS_VAPID_PUBLIC"))
            or (
                native
                and (
                    os.getenv("MEDOPS_NATIVE_PUSH") != "enabled"
                    or os.getenv("MEDOPS_PILOT")
                )
            )
            or not os.getenv("OIDC_ISSUER")
        ):
            abort(403)
        try:
            p = request.get_json()
            subscription = (native_push.validate if native else validate)(
                p["subscription"]
            )
            key = hashlib.sha256(
                (
                    subscription["provider"] + ":" + subscription["token"]
                    if native
                    else subscription["endpoint"]
                ).encode()
            ).hexdigest()
        except (ValueError, TypeError, KeyError, AttributeError):
            abort(400)
        with db() as q:
            q("DELETE FROM push_work WHERE device=?", (key,))
            q("DELETE FROM push_devices WHERE id=?", (key,))
            if p.get("enable") is True:
                q(
                    "INSERT INTO push_devices VALUES(?,?,?,?,?)",
                    (
                        key,
                        tenant,
                        actor,
                        json.dumps(subscription),
                        int(time.time()) + 86400 * 7,
                    ),
                )
        return dict(enabled=p.get("enable") is True)


def enqueue(q, tenant):
    now = int(time.time())
    for (device,) in q(
        "SELECT id FROM push_devices WHERE tenant=? AND expires>?", (tenant, now)
    ).fetchall():
        q("INSERT INTO push_work VALUES(?,?,0,?)", (uuid.uuid4().hex, device, now))


class Transport(requests.Session):
    def request(self, *a, **kw):
        kw["allow_redirects"] = False
        return super().request(*a, **kw)


def drain(db):
    if (
        (
            not os.getenv("MEDOPS_VAPID_PRIVATE")
            and os.getenv("MEDOPS_NATIVE_PUSH") != "enabled"
        )
        or os.getenv("MEDOPS_PILOT")
        or not os.getenv("OIDC_ISSUER")
    ):
        return
    from pywebpush import webpush

    now = int(time.time())
    with db() as q:
        q("DELETE FROM push_devices WHERE expires<=?", (now,))
        q("DELETE FROM push_work WHERE device NOT IN (SELECT id FROM push_devices)")
        jobs = q(
            "SELECT w.id,w.attempts,d.subscription,d.id FROM push_work w JOIN push_devices d ON d.id=w.device WHERE w.due<=? AND w.attempts<5 ORDER BY w.due LIMIT 10",
            (now,),
        ).fetchall()
    for key, n, source, device in jobs:
        with db() as q:
            if not q(
                "UPDATE push_work SET attempts=attempts+1,due=? WHERE id=? AND attempts=?",
                (now + 60 * 2**n, key, n),
            ).rowcount:
                continue
        try:
            p = json.loads(source)
            if "provider" in p:
                if os.getenv(
                    "MEDOPS_NATIVE_PUSH"
                ) != "enabled" or not native_push.configured(p["provider"]):
                    continue
                status = native_push.deliver(p)
            else:
                if not os.getenv("MEDOPS_VAPID_PRIVATE"):
                    continue
                with Transport() as session:
                    response = webpush(
                        subscription_info=validate(json.loads(source)),
                        data="Review the MedOps workspace",
                        vapid_private_key=os.environ["MEDOPS_VAPID_PRIVATE"],
                        vapid_claims={"sub": os.environ["MEDOPS_VAPID_CONTACT"]},
                        ttl=300,
                        timeout=5,
                        requests_session=session,
                    )
                    status = response.status_code
        except Exception as e:
            status = getattr(getattr(e, "response", None), "status_code", 0)
        with db() as q:
            if status in (404, 410):
                q(
                    "DELETE FROM push_devices WHERE id=? AND subscription=?",
                    (device, source),
                )
            if 200 <= status < 300:
                q("DELETE FROM push_work WHERE id=?", (key,))
