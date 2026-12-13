"""Bounded Kafka/Flink SQL acceptance job in the loopback stack."""

import os, time, tempfile, subprocess, json, pathlib
from confluent_kafka import Producer, Consumer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic

broker = "127.0.0.1:19092"
assert os.environ["KAFKA"] == broker
props = {"bootstrap.servers": broker}
admin = AdminClient(props)
for future in admin.create_topics(
    [NewTopic(t, 1, 1) for t in ("medops-global-drill", "medops-global-hourly")]
).values():
    future.result(15)
p = Producer(props)
for eid in ["first", "second", "second"]:
    p.produce(
        "medops-global-drill",
        json.dumps(
            dict(
                id=eid,
                workspace="fixture",
                action="profile",
                rev=1,
                at="2026-01-01T12:34:00+00:00",
            )
        ).encode(),
    )
assert not p.flush(10)
with tempfile.TemporaryDirectory() as tmp:
    # Exercise the same window query with a finite source and synchronous completion.
    query = (
        pathlib.Path("lake/stream.sql")
        .read_text()
        .replace("kafka:9092", broker)
        .replace("'medops-global'", "'medops-global-drill'")
        .replace(
            "'scan.startup.mode'",
            "'scan.bounded.mode'='latest-offset','scan.startup.mode'",
        )
    )
    path = pathlib.Path(tmp) / "job.sql"
    path.write_text(
        "SET 'execution.target'='local';\nSET 'parallelism.default'='1';\nSET 'table.dml-sync'='true';\n"
        + query
    )
    proc = subprocess.run(
        [
            os.environ["FLINK_HOME"] + "/bin/sql-client.sh",
            "-j",
            os.environ["FLINK_KAFKA_JAR"],
            "-f",
            str(path),
        ],
        timeout=100,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if proc.returncode or "[ERROR]" in proc.stdout:
        print(proc.stdout[-2400:])
        raise RuntimeError("Flink SQL job failed")
c = Consumer({**props, "group.id": "acceptance", "enable.auto.commit": False})
try:
    c.assign([TopicPartition("medops-global-hourly", 0, 0)])
    m = c.poll(10)
    assert m and not m.error()
    row = json.loads(m.value())
    assert (
        row["total"] == 2 and row["workspace"] == "fixture" and row["kind"] == "profile"
    ), row
    print("PASS Kafka → Flink SQL → Kafka, deduplicated count 2")
finally:
    c.close()
