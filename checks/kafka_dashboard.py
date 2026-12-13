"""Integration drill for a disposable loopback broker with an empty MedOps topic."""

import os, tempfile, threading, time, uuid

if (
    os.getenv("KAFKA") != "127.0.0.1:19092"
    or os.getenv("DATABASE_URL")
    or os.getenv("OIDC_ISSUER")
):
    raise SystemExit("Run only against the isolated local test broker")
with tempfile.TemporaryDirectory() as folder:
    os.environ["DB"] = folder + "/stream.db"
    import main, stream, integrations
    from confluent_kafka.admin import AdminClient, NewTopic

    broker = AdminClient({"bootstrap.servers": os.environ["KAFKA"]})
    topic = "medops-global"
    if topic not in broker.list_topics(timeout=8).topics:
        broker.create_topics([NewTopic(topic, 1, 1)])[topic].result(10)
    stop = threading.Event()
    consumer = threading.Thread(
        target=stream.consume,
        args=(main.db, "ui-" + uuid.uuid4().hex, stop.is_set),
        daemon=True,
    )
    consumer.start()
    try:
        with main.app.test_client() as client:
            key = client.get("/api").json["rows"][0]["id"]
            cutoff = time.monotonic() + 25
            while time.monotonic() < cutoff:
                with main.db() as q:
                    if q("SELECT COUNT(*) FROM observed").fetchone()[0]:
                        raise AssertionError("Expected a fresh database")
                if time.monotonic() > cutoff - 18:
                    break
                time.sleep(0.2)
            main.change(
                "sandbox", "synthetic", "escalate", dict(id=key, category="Evidence")
            )
            assert (
                integrations.deliver(main.db, None, "kafka", integrations.Sinks()) == 1
            )
            while time.monotonic() < cutoff:
                data = client.get("/live-revision").json
                if data["observed"] == data["revision"] == 1 and data["broker"]:
                    break
                time.sleep(0.2)
            else:
                raise AssertionError("No confirmed dashboard revision")
            print("PASS Kafka outbox to verified dashboard", data)
    finally:
        stop.set()
        consumer.join(4)
