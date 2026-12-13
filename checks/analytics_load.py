"""Isolated loopback test. No remote targets, credentials or customer data."""

import argparse, asyncio, os, sys, tempfile, subprocess, time, json, math
from pathlib import Path
import aiohttp, requests


def bench(users, reports=None):
    import uuid

    require = 1 <= users <= 5000
    if not require:
        raise ValueError("Invalid burst size")
    with tempfile.TemporaryDirectory() as tmp:
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "LANG", "PYTHONPATH", "LD_LIBRARY_PATH")
        }
        env.update(
            DB=tmp + "/trial.db",
            MODE="demo",
            LISTEN="127.0.0.1:18707",
            OPENBLAS_NUM_THREADS="1",
        )
        url = "http://127.0.0.1:18707"
        procs = []
        try:
            for cmd in [
                [
                    sys.executable,
                    "-m",
                    "gunicorn",
                    "--no-control-socket",
                    "-w",
                    "4",
                    "--threads",
                    "4",
                    "--keep-alive",
                    "8",
                    "--backlog",
                    "8192",
                    "-b",
                    "127.0.0.1:8099",
                    "main:app",
                ],
                ["./gateway"],
                [sys.executable, "main.py", "analytics"],
            ]:
                procs.append(
                    subprocess.Popen(
                        cmd,
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                )
            for _ in range(60):
                time.sleep(0.15)
                if any(p.poll() is not None for p in procs):
                    raise RuntimeError("Local server did not start")
                try:
                    if requests.get(url + "/health", timeout=1).ok:
                        break
                except requests.RequestException:
                    pass
            state = requests.get(url + "/api", timeout=10).json()
            prior = requests.get(url + "/command", timeout=10).json()
            t = time.perf_counter()
            reply = requests.post(
                url + "/api",
                json=dict(
                    action="pi_demo", rev=state["rev"], fields=dict(ticket="capacity")
                ),
                headers={"Idempotency-Key": uuid.uuid4().hex},
                timeout=15,
            )
            reply.raise_for_status()
            import sqlite3

            with sqlite3.connect(env["DB"]) as db:
                while time.perf_counter() - t < 20:
                    if (
                        db.execute("select rev from analytical_views").fetchone()[0]
                        == reply.json()["rev"]
                    ):
                        break
                    time.sleep(0.05)
                else:
                    raise RuntimeError("Agent refresh timeout")
            lag = (time.perf_counter() - t) * 1000
            snap = requests.get(url + "/command", timeout=10).json()
            assert snap["run"] != prior["run"] and len(snap["agents"]) == 12

            async def run(n, op):
                async with aiohttp.ClientSession(
                    connector=aiohttp.TCPConnector(limit=n),
                    timeout=aiohttp.ClientTimeout(total=45),
                ) as session:
                    gate = asyncio.Event()

                    async def one():
                        await gate.wait()
                        start = time.perf_counter()
                        try:
                            req = (
                                session.get(url + "/command")
                                if op == "dashboard"
                                else session.post(
                                    url + "/command",
                                    json=dict(
                                        action="predict",
                                        run=snap["run"],
                                        id=state["rows"][0]["id"],
                                    ),
                                )
                            )
                            async with req as response:
                                data = await response.json()
                                ok = (
                                    response.status == 200
                                    and data["run"] == snap["run"]
                                    and (
                                        len(data["agents"]) == 12
                                        if op == "dashboard"
                                        else 0 <= data["probability"] <= 1
                                    )
                                )
                        except Exception:
                            ok = False
                        return (time.perf_counter() - start) * 1000, ok

                    tasks = [asyncio.create_task(one()) for _ in range(n)]
                    await asyncio.sleep(0)
                    start = time.perf_counter()
                    gate.set()
                    results = await asyncio.gather(*tasks)
                    elapsed = time.perf_counter() - start
                    latency = sorted(x for x, _ in results)
                    errors = sum(not ok for _, ok in results)
                    p95 = latency[math.ceil(0.95 * n) - 1]
                    target = 2000 if op == "dashboard" else 500
                    return dict(
                        clients=n,
                        seconds=round(elapsed, 3),
                        errors=errors,
                        p95_ms=round(p95, 2),
                        target_ms=target,
                        passed=p95 < target and errors == 0,
                    )

            report = dict(
                environment="loopback synthetic single tenant",
                event_ms=round(lag, 1),
                event_passed=lag < 5000,
            )
            for op, n in [
                ("predict", min(50, users)),
                ("dashboard", min(250, users)),
                ("dashboard", users),
            ]:
                report[op + str(n)] = asyncio.run(run(n, op))
            if reports is not None:
                reports.append(report)
            print(json.dumps(report), flush=True)
            return (
                all(v["passed"] for v in report.values() if isinstance(v, dict))
                and report["event_passed"]
            )
        finally:
            for p in procs:
                p.terminate()
            for p in procs:
                p.wait(timeout=30)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--clients", type=int, default=5000)
    raise SystemExit(0 if bench(p.parse_args().clients) else 2)
