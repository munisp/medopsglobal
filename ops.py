"""Operations reports and private event notifications. No customer contact details."""

import os, time, hashlib, json, hmac, requests, datetime as dt
from flask import abort
import domain as d
import adjustments


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS signals(id TEXT PRIMARY KEY, payload TEXT, attempts INT, due BIGINT, sent INT)"
    )


def notify(q, event):
    if not os.getenv("OPS_WEBHOOK"):
        return
    payload = json.dumps(
        dict(id=event["id"], app=d.slug, kind=event["action"], at=event["at"])
    )
    q("INSERT INTO signals VALUES(?,?,0,0,0)", (event["id"], payload))


def drain(db):
    url = os.getenv("OPS_WEBHOOK")
    if not url:
        return
    if not url.startswith("https://"):
        raise ValueError("Private HTTPS endpoint required")
    now = int(time.time())
    with db() as q:
        rows = q(
            "SELECT id,payload,attempts FROM signals WHERE sent=0 AND attempts<6 AND due<=? ORDER BY due LIMIT 20",
            (now,),
        ).fetchall()
    for i, p, n in rows:
        with db() as q:
            if not q(
                "UPDATE signals SET attempts=attempts+1,due=? WHERE id=? AND attempts=? AND sent=0",
                (now + 60 * 2**n, i, n),
            ).rowcount:
                continue
        ts = str(int(time.time()))
        mac = hmac.new(
            os.environ["OPS_SIGNING_KEY"].encode(),
            (ts + "." + p).encode(),
            hashlib.sha256,
        ).hexdigest()
        try:
            r = requests.post(
                url,
                data=p,
                headers={
                    "Content-Type": "application/json",
                    "X-Time": ts,
                    "X-Signature": mac,
                    "Idempotency-Key": i,
                },
                timeout=5,
                allow_redirects=False,
            )
            if 200 <= r.status_code < 300:
                with db() as q:
                    q("UPDATE signals SET sent=1 WHERE id=?", (i,))
        except requests.RequestException:
            continue


def install(app, identity, db):
    @app.get("/finance")
    def finance():
        tenant, _, roles = identity()
        if "admin" not in roles:
            abort(403)
        now = int(time.time())
        with db() as q:
            data = q(
                "SELECT r.event,r.kind,r.invoice,r.cents,r.created,c.plan FROM receipts r JOIN contracts c ON c.ref=r.ref WHERE c.tenant=? ORDER BY r.created DESC LIMIT 500",
                (tenant,),
            ).fetchall()
            exceptions = q(
                "SELECT subject,status FROM contracts WHERE tenant=? AND (status IN ('past_due','stop_requested') OR (status='pending' AND updated<?) OR (status='paid' AND until_at<=?))",
                (tenant, now - 86400, now),
            ).fetchall()
            return dict(
                recent=[
                    dict(event=e, kind=k, invoice=i, cents=a, at=t, plan=p)
                    for e, k, i, a, t, p in data
                ],
                adjustments=adjustments.report(q, tenant),
                exceptions=exceptions,
            )
