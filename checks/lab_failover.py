"""Disposable two-instance PostgreSQL replication and promotion rehearsal on loopback."""

import json, os, subprocess, tempfile, time
from pathlib import Path
import psycopg


def drill():
    with tempfile.TemporaryDirectory(prefix="iqpg-") as tmp:
        env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH") if k in os.environ}
        env["HOME"] = tmp
        a, b = [Path(tmp, k) for k in ["primary", "replica"]]

        def run(*args):
            return subprocess.run(
                args, check=True, env=env, stdout=subprocess.DEVNULL, timeout=80
            )

        def start(folder, port):
            run(
                "pg_ctl",
                "-D",
                folder,
                "-l",
                folder / "lab.log",
                "-o",
                f"-c listen_addresses=127.0.0.1 -p {port} -c unix_socket_directories=''",
                "-w",
                "start",
            )

        def connect(port):
            return psycopg.connect(
                host="127.0.0.1",
                password=secret,
                port=port,
                dbname="postgres",
                user="fixture",
                connect_timeout=4,
                autocommit=True,
            )

        def stop(folder, mode):
            run("pg_ctl", "-D", folder, "-m", mode, "-w", "stop")

        secret = os.urandom(24).hex()
        pw = Path(tmp, "bootstrap")
        pw.write_text(secret)
        client = Path(tmp, ".pgpass")
        client.write_text("127.0.0.1:15401:*:fixture:" + secret + "\n")
        client.chmod(0o600)
        env["PGPASSFILE"] = str(client)
        run(
            "initdb",
            "--auth-host=scram-sha-256",
            "--pwfile",
            pw,
            "--no-locale",
            "-E",
            "UTF8",
            "-U",
            "fixture",
            "-D",
            a,
        )
        try:
            start(a, 15401)
            with connect(15401) as src:
                src.execute(
                    "CREATE TABLE lab_claims (seq INTEGER PRIMARY KEY,paid BIGINT)"
                )
                src.execute(
                    "INSERT INTO lab_claims SELECT i,i*101 FROM generate_series(1,1000) i"
                )
                run(
                    "pg_basebackup",
                    "-h",
                    "127.0.0.1",
                    "-p",
                    "15401",
                    "-U",
                    "fixture",
                    "-D",
                    b,
                    "-R",
                    "-c",
                    "fast",
                )
                start(b, 15402)
                with connect(15402) as dst:
                    until = time.monotonic() + 30
                    while not src.execute(
                        "SELECT count(*) FROM pg_stat_replication WHERE state='streaming'"
                    ).fetchone()[0]:
                        if time.monotonic() > until:
                            raise RuntimeError("No streaming standby")
                        time.sleep(0.05)
                    src.execute("ALTER SYSTEM SET synchronous_standby_names='*'")
                    src.execute("SELECT pg_reload_conf()")
                    until = time.monotonic() + 15
                    while not src.execute(
                        "SELECT count(*) FROM pg_stat_replication WHERE sync_state='sync'"
                    ).fetchone()[0]:
                        if time.monotonic() > until:
                            raise RuntimeError("No synchronous standby")
                        time.sleep(0.05)
                    src.execute("SET statement_timeout='15s'")
                    src.execute("SET synchronous_commit='remote_apply'")
                    for i in range(10):
                        src.execute(
                            "INSERT INTO lab_claims SELECT i,i*101 FROM generate_series(%s::int,%s::int) i",
                            (1001 + i * 100, 1100 + i * 100),
                        )
                    check = "SELECT count(*),sum(paid),md5(string_agg(seq::text||'/'||paid::text,',' ORDER BY seq)) FROM lab_claims"
                    expected = src.execute(check).fetchone()
                    if not dst.execute("SELECT pg_is_in_recovery()").fetchone()[0]:
                        raise RuntimeError("Missing standby")
                    start_time = time.monotonic()
                    stop(a, "immediate")
                    run("pg_ctl", "-D", b, "-w", "promote")
                    with connect(15402) as new:
                        actual = new.execute(check).fetchone()
                        if actual != expected:
                            raise RuntimeError("Acknowledged data mismatch")
                        new.execute("INSERT INTO lab_claims VALUES (2001,101)")
                        duration = round(time.monotonic() - start_time, 4)
                        return dict(
                            synthetic=True,
                            production_approved=False,
                            scope="isolated loopback, synchronous replica, manual promotion",
                            committed=expected[0],
                            recovered=actual[0],
                            lost=0,
                            first_write_seconds=duration,
                            within_1800s=duration <= 1800,
                        )
        finally:
            for folder in (b, a):
                if (folder / "postmaster.pid").exists():
                    stop(folder, "fast")


if __name__ == "__main__":
    print(json.dumps(drill()))
