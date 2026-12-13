"""Synthetic loopback load qualification. The HTTP client never targets a customer."""

import os, tempfile, json, math, concurrent.futures, time, subprocess, datetime as dt, argparse
from pathlib import Path
import requests


def run(a):
    require = a.requests >= a.concurrency >= 1 and a.claims >= 4 and a.workers >= 1
    if not require:
        raise ValueError("Check scale")
    with tempfile.TemporaryDirectory() as tmp:
        for key in list(os.environ):
            if key.startswith(
                ("MEDOPS_", "STRIPE_", "PAYER_", "MODEL_", "OPS_", "EDI_", "FHIR_")
            ) or key in (
                "DATABASE_URL",
                "OIDC_ISSUER",
                "KAFKA",
                "REDIS_URL",
                "TEMPORAL",
            ):
                os.environ.pop(key)
        os.environ.update(DB=tmp + "/test.db", MODE="demo")
        import main

        s = main.d.seed(main.today())
        for i in range(a.claims - 4):
            c = dict(
                s["items"][i % 4],
                id=f"demo{i}",
                name=f"SIM{i}",
                amount=(i % 50 + 1) * 10000,
                owner=f"team{i%20}",
            )
            s["items"].append(c)
        with main.db() as q:
            q("INSERT INTO spaces VALUES(?,?,?)", ("sandbox", 0, json.dumps(s)))
        base = "http://127.0.0.1:18213/"
        proc = subprocess.Popen(
            [
                "python",
                "-m",
                "gunicorn",
                "--no-control-socket",
                "-w",
                str(a.workers),
                "-b",
                "127.0.0.1:18213",
                "main:app",
            ],
            stdout=subprocess.DEVNULL,
        )

        def hit(i):
            path = [
                "live-revision",
                "mobile/overview",
                "decision-support",
                "api",
                "mobile/tasks",
            ][i % 5]
            start = time.perf_counter()
            try:
                res = requests.get(base + path, timeout=20)
                obj = res.json()
                ok = res.status_code == 200 and (
                    path != "api" or len(obj["rows"]) == a.claims
                )
            except Exception:
                ok = False
            return path, (time.perf_counter() - start) * 1000, ok

        try:
            for _ in range(100):
                time.sleep(0.1)
                if proc.poll() != None:
                    raise RuntimeError("Server did not start")
                try:
                    if requests.get(base + "health", timeout=1).ok:
                        break
                except requests.RequestException:
                    pass
            start = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=a.concurrency
            ) as pool:
                r = list(pool.map(hit, range(a.requests)))
            elapsed = time.perf_counter() - start
        finally:
            proc.terminate()
            proc.wait(timeout=35)

    def p95(samples):
        return round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 1)

    errors = sum(not x[2] for x in r)
    delay = p95([x[1] for x in r])
    result = dict(
        kind="capacity",
        environment="synthetic",
        date=str(dt.date.today()),
        requests=a.requests,
        claims=a.claims,
        concurrency=a.concurrency,
        errors=errors,
        p95_ms=delay,
        target_ms=a.target,
        requests_sec=round(a.requests / elapsed, 2),
        by_path={k: p95([x[1] for x in r if x[0] == k]) for k in set(x[0] for x in r)},
        passed=not errors and delay <= a.target,
    )
    print(json.dumps(result))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for flag, n in (
        ("requests", 1000),
        ("concurrency", 20),
        ("claims", 1000),
        ("workers", 4),
        ("target", 1500),
    ):
        p.add_argument("--" + flag, type=int, default=n)
    raise SystemExit(0 if run(p.parse_args())["passed"] else 2)
