"""One durable delivery per destination. No remote I/O under a database transaction."""

import hashlib, json, logging, os, subprocess, sys, time, uuid, requests
from domain import slug
from pathlib import Path


import urllib.request
import healthcheck


def payment_intent(ref, source, destination, minor):
    if type(minor) != int or minor <= 0 or not ref:
        raise ValueError("Invalid payment")
    return dict(
        homeTransactionId=ref,
        **{"from": source},
        to=destination,
        amountType="SEND",
        currency="USD",
        amount=f"{minor//100}.{minor%100:02}",
        transactionType="TRANSFER",
    )


def preview_sdk(intent):
    # Restricted to the developer's local Mojaloop simulator.
    req = urllib.request.Request(
        "http://127.0.0.1:4001/transfers",
        json.dumps(intent).encode(),
        {"Content-Type": "application/json", "Accept": "application/json"},
    )
    return json.load(urllib.request.urlopen(req, timeout=10))


FLAGS = {
    "kafka": "KAFKA",
    "redis": "REDIS_URL",
    "opensearch": "OPENSEARCH",
    "fluvio": "FLUVIO",
    "tigerbeetle": "TB_ADDRESSES",
    "dapr": "DAPR_PORT",
}


def targets():
    out = [k for k, f in FLAGS.items() if os.getenv(f)]
    if os.getenv("TB_WORKER") == "external" and "tigerbeetle" not in out:
        out.append("tigerbeetle")
    if "dapr" in out and "kafka" in out:
        out.remove("kafka")
    return out


def local_targets():
    return [
        k
        for k in targets()
        if k != "tigerbeetle" or os.getenv("TB_WORKER") != "external"
    ]


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS journals (id TEXT PRIMARY KEY,tenant TEXT,debit TEXT,credit TEXT,cents BIGINT)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS fanout_retries (id TEXT PRIMARY KEY,tenant TEXT,dest TEXT,source TEXT,actor TEXT,ticket TEXT,stamp BIGINT)"
    )
    q(
        "CREATE TABLE IF NOT EXISTS fanout (dest TEXT,tenant TEXT,source TEXT,seq BIGINT,state TEXT,tries INTEGER,due BIGINT,lease TEXT,updated BIGINT,failure TEXT,PRIMARY KEY(dest,tenant,source))"
    )
    q("CREATE INDEX IF NOT EXISTS fanout_due ON fanout(dest,state,due)")
    q("CREATE INDEX IF NOT EXISTS fanout_seq ON fanout(dest,tenant,seq,state)")
    q(
        "CREATE TABLE IF NOT EXISTS runtime_health (component TEXT PRIMARY KEY,stamp BIGINT)"
    )
    q("CREATE INDEX IF NOT EXISTS event_pending ON events(sent,tenant,rev)")


def retry(q, t, k, eid, actor, ticket):
    if k not in targets():
        return False
    now = int(time.time())
    if not q(
        "UPDATE fanout SET state='queued',tries=0,due=0,updated=?,failure='' WHERE tenant=? AND dest=? AND source=? AND state='review'",
        (now, t, k, eid),
    ).rowcount:
        return False
    q(
        "INSERT INTO fanout_retries VALUES(?,?,?,?,?,?,?)",
        (uuid.uuid4().hex, t, k, eid, actor, ticket, now),
    )
    return True


def beat(db, component):
    with db() as q:
        q(
            "INSERT INTO runtime_health VALUES(?,?) ON CONFLICT(component) DO UPDATE SET stamp=excluded.stamp",
            (component, int(time.time())),
        )


def stage(q, t, eid, seq, journal=False):
    for k in targets():
        if (k == "tigerbeetle") != journal:
            continue
        q(
            "INSERT INTO fanout VALUES(?,?,?,?,'queued',0,0,'',?,'') ON CONFLICT DO NOTHING",
            (k, t, eid, seq, int(time.time())),
        )


def backfill(db):
    while _page(db) >= 500:
        pass


def _page(db):
    count = 0
    # Existing events marked as sent remain historical. Previously unmirrored journals are opt-in.
    with db() as q:
        if set(targets()) - {"tigerbeetle"}:
            for t, eid, seq in q(
                "SELECT tenant,id,rev FROM events e WHERE sent=0 AND NOT EXISTS(SELECT 1 FROM fanout f WHERE f.tenant=e.tenant AND f.source=e.id AND f.dest!='tigerbeetle') ORDER BY rev LIMIT 500"
            ).fetchall():
                stage(q, t, eid, seq)
                count += 1
        if os.getenv("TB_BACKFILL") == "yes" and "tigerbeetle" in targets():
            for t, eid in q(
                "SELECT tenant,id FROM journals j WHERE NOT EXISTS(SELECT 1 FROM fanout f WHERE f.tenant=j.tenant AND f.source=j.id AND f.dest='tigerbeetle') LIMIT 500"
            ).fetchall():
                stage(q, t, eid, 0, True)
                count += 1
    return count


def projection(t, raw):
    event = json.loads(raw)
    data = {k: event[k] for k in ("id", "action", "at", "rev")}
    data["workspace"] = hashlib.sha256(t.encode()).hexdigest()
    return data


def tb_batch(rows, mode="post"):
    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("ledger_bridge.py")), mode],
        input=json.dumps(rows),
        text=True,
        capture_output=True,
        timeout=18,
        check=True,
    )
    ids = json.loads(result.stdout)
    if len(ids) != len(rows):
        raise ValueError("Incomplete ledger batch")
    return ids


def reconcile(db, tenant):
    with db() as q:
        rows = q(
            "SELECT tenant,id,debit,credit,cents FROM journals WHERE tenant=? ORDER BY id",
            (tenant,),
        ).fetchall()
    for offset in range(0, len(rows), 50):
        tb_batch(rows[offset : offset + 50], "verify")
    return len(rows)


class Sinks:
    def __init__(self):
        self.kafka = None
        self.cache = None

    def send(self, k, data):
        if k == "tigerbeetle":
            return tb_batch([data])
        key = data["workspace"]
        body = json.dumps(data, separators=(",", ":")).encode()
        if k == "kafka":
            from confluent_kafka import Producer

            if self.kafka is None:
                self.kafka = Producer(
                    {
                        **json.loads(os.getenv("KAFKA_OPTIONS") or "{}"),
                        "bootstrap.servers": os.environ["KAFKA"],
                        "enable.idempotence": True,
                        "acks": "all",
                        "message.timeout.ms": 12000,
                    }
                )
            result = []
            self.kafka.produce(
                slug,
                key=key,
                value=body,
                on_delivery=lambda err, msg: result.append(err),
            )
            if self.kafka.flush(15) or result != [None]:
                raise RuntimeError("Kafka delivery failed")
        elif k == "dapr":
            port = int(os.environ["DAPR_PORT"])
            headers = {"Content-Type": "application/json"}
            if os.getenv("DAPR_API_TOKEN"):
                headers["dapr-api-token"] = os.environ["DAPR_API_TOKEN"]
            resp = requests.post(
                f"http://127.0.0.1:{port}/v1.0/publish/bus/{slug}",
                params={"metadata.rawPayload": "true", "metadata.partitionKey": key},
                data=body,
                headers=headers,
                timeout=8,
                allow_redirects=False,
            )
            if resp.status_code != 204:
                raise RuntimeError("Dapr rejected event")
        elif k == "opensearch":
            headers = {"Content-Type": "application/json"}
            if os.getenv("SEARCH_AUTH"):
                headers["Authorization"] = os.environ["SEARCH_AUTH"]
            res = requests.put(
                os.environ["OPENSEARCH"].rstrip("/")
                + "/"
                + slug
                + "/_doc/"
                + data["id"],
                headers=headers,
                data=body,
                timeout=8,
                allow_redirects=False,
            )
            if res.status_code not in (200, 201):
                raise RuntimeError("Index request failed")
        elif k == "redis":
            import redis

            if self.cache is None:
                self.cache = redis.from_url(
                    os.environ["REDIS_URL"], socket_connect_timeout=3, socket_timeout=3
                )
            self.cache.eval(
                "local v=redis.call('GET',KEYS[1]); if not v or cjson.decode(v).rev<=tonumber(ARGV[1]) then redis.call('SETEX',KEYS[1],3600,ARGV[2]); return 1 end; return 0",
                1,
                slug + ":latest:" + key,
                data["rev"],
                body,
            )
        elif k == "fluvio":
            subprocess.run(
                ["fluvio", "produce", slug], input=body + b"\n", check=True, timeout=10
            )
        else:
            raise ValueError("Unknown destination")


def claim(db, dsn, k):
    now = int(time.time())
    with db() as q:
        row = q(
            "SELECT tenant,source,tries FROM fanout f WHERE dest=? AND state IN ('queued','sending') AND due<=? AND NOT EXISTS(SELECT 1 FROM fanout p WHERE p.dest=f.dest AND p.tenant=f.tenant AND p.seq<f.seq AND p.state!='sent') ORDER BY due,seq,source LIMIT 1"
            + (" FOR UPDATE SKIP LOCKED" if dsn else ""),
            (k, now),
        ).fetchone()
        if not row:
            return
        t, eid, n = row
        lease = uuid.uuid4().hex
        q(
            "UPDATE fanout SET state='sending',lease=?,tries=tries+1,due=?,updated=? WHERE dest=? AND tenant=? AND source=?",
            (lease, now + 75, now, k, t, eid),
        )
        if k == "tigerbeetle":
            data = q(
                "SELECT tenant,id,debit,credit,cents FROM journals WHERE tenant=? AND id=?",
                (t, eid),
            ).fetchone()
        else:
            raw = q(
                "SELECT body FROM events WHERE tenant=? AND id=?", (t, eid)
            ).fetchone()
            data = projection(t, raw[0]) if raw else None
        return (t, eid, n, lease, data)


def deliver(db, dsn, k, sinks, limit=100):
    count = 0
    for _ in range(limit):
        job = claim(db, dsn, k)
        if not job:
            break
        t, eid, n, lease, data = job
        try:
            if data is None:
                raise ValueError("Missing source")
            sinks.send(k, data)
            state, err, due = "sent", "", 0
        except Exception as e:
            state, err, due = (
                ("review" if n >= 7 else "queued"),
                type(e).__name__,
                int(time.time()) + min(600, 2 ** min(10, n + 2)),
            )
            logging.warning("Integration %s %s attempt %d", k, err, n + 1)
        with db() as q:
            if dsn and k != "tigerbeetle":
                q("SELECT id FROM events WHERE id=? FOR UPDATE", (eid,)).fetchone()
            if not q(
                "UPDATE fanout SET state=?,failure=?,due=?,updated=?,lease='' WHERE dest=? AND tenant=? AND source=? AND lease=?",
                (state, err, due, int(time.time()), k, t, eid, lease),
            ).rowcount:
                continue
            if state == "sent":
                count += 1
                if k != "tigerbeetle":
                    q(
                        "UPDATE events SET sent=1 WHERE tenant=? AND id=? AND NOT EXISTS(SELECT 1 FROM fanout WHERE source=? AND tenant=? AND dest!='tigerbeetle' AND state!='sent')",
                        (t, eid, eid, t),
                    )
    return count


def publish():
    from main import db, dsn
    from concurrent.futures import ThreadPoolExecutor

    backfill(db)
    sinks = Sinks()
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(deliver, db, dsn, k, sinks) for k in local_targets()]
        return sum(x.result() for x in jobs)


def status(q, t):
    rows = q(
        "SELECT dest,state,count(*),min(updated),max(updated) FROM fanout WHERE tenant=? GROUP BY dest,state",
        (t,),
    ).fetchall()
    components = {
        name: stamp
        for name, stamp in q("SELECT component,stamp FROM runtime_health").fetchall()
    }
    warnings = []
    if os.getenv("MODE") == "deployed":
        limits = {
            os.getenv("SCHEDULER", "temporal"): 900,
        }
        if os.getenv("KAFKA_CONSUMER") == "1":
            limits["consumer"] = 90
        if os.getenv("OUTBOX_MODE") == "dedicated":
            limits.update({"outbox": 90, **{dest: 450 for dest in targets()}})
        warnings = [
            k + " heartbeat missing or stale"
            for k, threshold in limits.items()
            if time.time() - components.get(k, 0) > threshold
        ]
    for dest, state, n, lo, hi in rows:
        if state == "review" or (
            state != "sent" and (dest not in targets() or time.time() - lo > 900)
        ):
            warnings.append(f"{dest} has {n} {state} deliveries")
    untracked = q(
        "SELECT COUNT(*) FROM journals j WHERE tenant=? AND NOT EXISTS(SELECT 1 FROM fanout f WHERE f.tenant=j.tenant AND f.source=j.id AND f.dest='tigerbeetle')",
        (t,),
    ).fetchone()[0]
    if "tigerbeetle" in targets() and untracked:
        warnings.append("Unmirrored historical journal entries")
    return dict(
        enabled=targets(),
        warnings=warnings,
        untracked_journals=untracked,
        heartbeats=components,
        delivery=[
            dict(destination=k, state=s, count=n, oldest_update=lo, latest_update=hi)
            for k, s, n, lo, hi in rows
        ],
        exceptions=[
            dict(destination=k, source=e, attempts=n, error=f)
            for k, e, n, f in q(
                "SELECT dest,source,tries,failure FROM fanout WHERE tenant=? AND state='review' ORDER BY updated LIMIT 100",
                (t,),
            ).fetchall()
        ],
    )


def run():
    from main import db, dsn
    import threading

    if not targets():
        raise RuntimeError("Enable at least one destination")

    def loop(k):
        sinks = Sinks()
        while True:
            try:
                deliver(db, dsn, k, sinks, limit=20)
                beat(db, k)
                healthcheck.beat("outbox")
            except Exception:
                logging.exception("Delivery cycle failed for %s", k)
            time.sleep(1)

    backfill(db)
    for k in local_targets():
        threading.Thread(target=loop, args=(k,), daemon=True).start()
    while True:
        beat(db, "outbox")
        healthcheck.beat("outbox")
        time.sleep(15)


if __name__ == "__main__":
    if sys.argv[1:] == ["serve"]:
        run()
    elif sys.argv[1:] == ["reconcile"]:
        from main import db

        print(
            "Verified journal entries", reconcile(db, os.environ["AUTOMATION_TENANT"])
        )
    else:
        publish()
