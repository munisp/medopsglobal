"""Build workspace activity counts from the MedOps Global topic with replay protection."""

import hashlib, json, os, time
import integrations
import healthcheck
from domain import slug


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS observed (id TEXT PRIMARY KEY,tenant TEXT,action TEXT,rev BIGINT,stamp BIGINT)"
    )
    q("CREATE INDEX IF NOT EXISTS observed_tenant ON observed(tenant,rev)")
    q(
        "CREATE TABLE IF NOT EXISTS rejected_messages (part INTEGER,position_id BIGINT,stamp BIGINT,PRIMARY KEY(part,position_id))"
    )


def record(db, msg):
    try:
        data = json.loads(msg.value())
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ValueError()
    except (TypeError, ValueError):
        data = {}
    with db() as q:
        event = q(
            "SELECT tenant,body FROM events WHERE id=?", (data.get("id", ""),)
        ).fetchone()
        if (
            not event
            or data != integrations.projection(*event)
            or msg.key() != data["workspace"].encode()
        ):
            q(
                "INSERT INTO rejected_messages VALUES(?,?,?) ON CONFLICT DO NOTHING",
                (msg.partition(), msg.offset(), int(time.time())),
            )
            return False
        q(
            "INSERT INTO observed VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
            (data["id"], event[0], data["action"], data["rev"], int(time.time())),
        )
        return True


def activity(q, t):
    return [
        dict(action=a, count=n, latest=m)
        for a, n, m in q(
            "SELECT action,count(*),max(rev) FROM observed WHERE tenant=? GROUP BY action ORDER BY max(rev) DESC",
            (t,),
        ).fetchall()
    ]


def cache_revision(tenant):
    if not os.getenv("REDIS_URL"):
        return None
    try:
        import redis

        key = slug + ":latest:" + hashlib.sha256(tenant.encode()).hexdigest()
        r = redis.from_url(
            os.environ["REDIS_URL"], socket_connect_timeout=1, socket_timeout=1
        )
        with r:
            raw = r.get(key)
            if raw:
                return int(json.loads(raw)["rev"])
    except Exception:
        return None


def consume(db, group, stop=None):
    from confluent_kafka import Consumer

    c = Consumer(
        {
            **json.loads(os.getenv("KAFKA_OPTIONS") or "{}"),
            "bootstrap.servers": os.environ["KAFKA"],
            "group.id": group,
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "auto.offset.reset": "earliest",
        }
    )
    c.subscribe([slug])
    last = 0
    try:
        while not stop or not stop():
            msg = c.poll(1)
            if msg is not None:
                if msg.error():
                    raise RuntimeError("Kafka consumer error")
                record(db, msg)
                c.commit(message=msg, asynchronous=False)
            if time.monotonic() - last > 10:
                integrations.beat(db, "consumer")
                healthcheck.beat("consumer")
                last = time.monotonic()
    finally:
        c.close()


if __name__ == "__main__":
    from main import db

    consume(db, os.getenv("KAFKA_GROUP", "medops-global-activity-v1"))
