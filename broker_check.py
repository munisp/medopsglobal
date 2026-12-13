"""Local Kafka protocol test with librdkafka's in-process broker."""

import tempfile, os
from confluent_kafka import Producer

with tempfile.TemporaryDirectory() as folder:
    os.environ["DB"] = folder + "/broker.db"
    if os.getenv("DATABASE_URL") or os.getenv("OIDC_ISSUER"):
        raise RuntimeError("Use a fresh demo environment")
    for key in [
        "DAPR_PORT",
        "OPENSEARCH",
        "REDIS_URL",
        "FLUVIO",
        "KAFKA_OPTIONS",
        "OPS_WEBHOOK",
    ]:
        os.environ.pop(key, None)
    import main, integrations

    broker = Producer({"test.mock.num.brokers": 1})
    target = next(iter(broker.list_topics(timeout=5).brokers.values()))
    os.environ["KAFKA"] = f"{target.host}:{target.port}"
    state, _ = main.change("trial", "owner")
    p = {"id": state["items"][0]["id"]}
    if main.d.slug == "govwiniq":
        a = "profile"
        p.update(skills="demo")
    elif main.d.slug == "medops-global":
        a = "prepare"
        p.update(proof="demo")
    else:
        a = "new"
        p.update(name="demo", city="Lagos", plan="Standard", sponsor="sample")
    main.change("trial", "owner", a, p)
    integrations.publish()
    with main.db() as q:
        assert q("SELECT COUNT(*) FROM events WHERE sent=1").fetchone()[0] == 1
    print(main.d.slug, "Kafka protocol passed")
