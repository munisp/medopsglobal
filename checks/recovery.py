"""Run against the isolated stack-check database, never a customer database."""

import os, json, hashlib, subprocess, time, uuid, statistics, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import psycopg
from psycopg import sql

URL = "postgresql://fixture@127.0.0.1:15437/postgres"
if (
    os.environ.get("DATABASE_URL") != URL
    or os.getenv("MODE", "demo") != "demo"
    or os.getenv("OIDC_ISSUER")
):
    raise RuntimeError("Use isolated PostgreSQL")
import main
from unittest.mock import patch

tenants = [uuid.uuid4().hex for _ in range(8)]


def exercise(t):
    elapsed = []
    with main.app.test_client() as client:
        for i in range(25):
            start = time.monotonic()
            if i % 5 == 0:
                r = client.post(
                    "/api",
                    headers={"Idempotency-Key": uuid.uuid4().hex, "X-Synthetic": t},
                    json=dict(
                        action="new",
                        fields=dict(
                            name="private" + str(i),
                            payer="Private payer",
                            reason="Eligibility",
                            amount="100",
                            due="2030-01-01",
                            owner="Alice",
                        ),
                        rev=i // 5,
                    ),
                )
            else:
                r = client.get("/api", headers={"X-Synthetic": t})
            assert r.status_code == 200 and r.json["rev"] == i // 5 + 1
            elapsed.append(time.monotonic() - start)
    return elapsed


def snapshot(dsn):
    with psycopg.connect(dsn) as conn:
        tables = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public'"
        ).fetchall()
        results = {}
        for (table,) in tables:
            h = hashlib.sha256()
            stmt = sql.SQL("SELECT row_to_json(r)::text FROM {} r ORDER BY 1").format(
                sql.Identifier(table)
            )
            rows = conn.execute(stmt)
            for (row,) in rows:
                h.update((row + "\n").encode())
            results[table] = [rows.rowcount, h.hexdigest()]
        assert all(
            conn.execute("SELECT rev FROM spaces WHERE tenant=%s", (t,)).fetchone()
            == (5,)
            for t in tenants
        )
        return results


start = time.monotonic()
with patch.object(
    main,
    "identity",
    side_effect=lambda: (main.request.headers["X-Synthetic"], "operator", ["admin"]),
), ThreadPoolExecutor(8) as pool:
    samples = sorted(v for batch in pool.map(exercise, tenants) for v in batch)
duration = time.monotonic() - start
print(
    json.dumps(
        dict(
            requests=len(samples),
            writers=8,
            elapsed_s=round(duration, 2),
            p95_ms=round(samples[189] * 1000, 1),
            requests_per_second=round(len(samples) / duration, 1),
        )
    ),
    flush=True,
)
from cryptography.fernet import Fernet
import exchange

os.environ["EDI_FILE_KEY"] = Fernet.generate_key().decode()
synthetic = uuid.uuid4().hex
with main.db() as q:
    q(
        "INSERT INTO edi_files VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            tenants[0],
            synthetic,
            synthetic,
            "835",
            "received",
            "mailbox",
            "test",
            exchange.seal(synthetic),
            "",
            1,
        ),
    )
    q(
        "INSERT INTO edi_cursor VALUES(?,?,?,?)",
        (tenants[0], synthetic, exchange.seal("resume-" + synthetic), 1),
    )
source = snapshot(URL)
with tempfile.TemporaryDirectory() as directory:
    path = directory + "/copy.dump"
    subprocess.run(["pg_dump", "-Fc", "-f", path, URL], check=True)
    target = "restore_" + uuid.uuid4().hex
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
    dest = URL.rsplit("/", 1)[0] + "/" + target
    start = time.monotonic()
    subprocess.run(
        [
            "pg_restore",
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-acl",
            "-d",
            dest,
            path,
        ],
        check=True,
    )
    restored = snapshot(dest)
    with psycopg.connect(dest) as c:
        for table, column, key, value in [
            ("edi_files", "payload", "id", synthetic),
            ("edi_cursor", "token", "scope", "resume-" + synthetic),
        ]:
            query = sql.SQL("SELECT {} FROM {} WHERE tenant=%s AND {}=%s").format(
                *map(sql.Identifier, (column, table, key))
            )
            assert (
                exchange.read(c.execute(query, (tenants[0], synthetic)).fetchone()[0])
                == value
            )
    print("PASS restored EDI envelope and mailbox cursor")
    if source != restored:
        raise RuntimeError("Restored logical data differs")
    print(
        json.dumps(
            dict(
                tables_verified=len(source),
                rows=sum(n for n, h in source.values()),
                restore_and_verify_s=round(time.monotonic() - start, 3),
            )
        ),
        flush=True,
    )
