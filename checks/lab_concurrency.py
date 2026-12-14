"""Isolated localhost only. Exercise the real command handler with ephemeral test identities."""

import asyncio, json, os, sys, subprocess, tempfile, time, socket, sqlite3
from pathlib import Path
from itsdangerous import URLSafeTimedSerializer
from checks.analytics_observations import aggregate


def server():
    from flask import Flask, abort, request
    import main, command_center

    app = Flask("iq-trial")
    keys = URLSafeTimedSerializer(os.environ["LAB_SIGNER"], salt="local-synthetic")

    def identity():
        try:
            uid = keys.loads(request.headers["Lab-Trial"], max_age=180)
            if type(uid) is not int or not 0 <= uid <= 5000:
                raise ValueError()
        except Exception:
            abort(401)
        return f"LAB-{uid%5 if uid<5000 else 5}", str(uid), ["admin"]

    command_center.install(
        app,
        main.db,
        identity,
        main.change,
        main.products_for,
        main.today,
        lambda: False,
    )

    import revenue_api

    revenue_api.install(app, main.db, identity, main.products_for, False)

    @app.get("/fixture")
    def fixture():
        tenant, actor, _ = identity()
        state, rev = main.change(tenant, actor)
        return dict(id=state["items"][0]["id"], rev=rev)

    @app.post("/advance")
    def advance():
        tenant, actor, _ = identity()
        if tenant != "LAB-5":
            abort(403)
        state, rev = main.change(tenant, actor)
        _, rev = main.change(
            tenant,
            actor,
            "note",
            dict(
                id=state["items"][0]["id"],
                note="Load fixture",
                due=state["items"][0]["due"],
                owner="Ari",
            ),
            rev,
            "write" + str(rev),
        )
        return dict(rev=rev)

    return app


def drive(url, db, key, number, n, mix, start, denial=False):
    return asyncio.run(
        trial(
            url,
            db,
            URLSafeTimedSerializer(key, salt="local-synthetic"),
            number,
            n,
            mix,
            start,
            denial,
        )
    )


async def trial(url, db, keys, number, n, mix, start, denial=False):
    import aiohttp

    headers = [{"Lab-Trial": keys.dumps(i)} for i in range(n)] + [
        {"Lab-Trial": keys.dumps(5000)}
    ]
    async with aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(limit=n + 60),
        timeout=aiohttp.ClientTimeout(total=40),
        trust_env=False,
    ) as s:
        async with s.get(url + "/command") as res:
            if res.status != 401:
                raise RuntimeError("Identity check failed")
        ids = []
        runs = []
        for i in range(5):
            async with s.get(url + "/fixture", headers=headers[i]) as r:
                ids.append((await r.json())["id"])
            async with s.get(url + "/command", headers=headers[i]) as r:
                runs.append((await r.json())["run"])
        if len(set(runs)) != 5:
            raise RuntimeError("Tenant projections not distinct")
        gate = asyncio.Event()

        def tick():
            return time.monotonic_ns() // 1000000

        if denial and mix == 2:
            from cms_v28 import digest
            import denial_model

            cells = denial_model.table(
                {digest(["Plan", "PT"]): [[100, 95 if i else 1] for i in range(8)]}
            )
            model = dict(version=digest(cells), cells=cells)
            payload = [
                dict(
                    op="predict",
                    model=model,
                    payer="Plan",
                    specialty="PT",
                    features=dict(zip(denial_model.FLAGS, [False, False, bool(i % 2)])),
                )
                for i in range(50)
            ]

        async def one(i, op):
            await gate.wait()
            t = tick()
            data = dict(
                run=str(number),
                tenant=str(i % 5 if i != n else 5),
                user=str(i),
                operation=op,
                start_ms=t,
                authenticated=True,
                ok=False,
            )
            try:
                if op == "dashboard":
                    async with s.get(url + "/command", headers=headers[i]) as r:
                        z = await r.json()
                        data["ok"] = (
                            r.status == 200
                            and z["run"] == runs[i % 5]
                            and len(z["agents"]) == 12
                        )
                elif op == "predict" and denial:
                    async with s.post(
                        url + "/revenue", headers=headers[i], json=payload[i]
                    ) as r:
                        z = await r.json()
                        data["ok"] = (
                            r.status == 200
                            and z["version"] == model["version"]
                            and z["review"] == bool(i % 2)
                            and z["shadow"] is True
                        )
                elif op == "predict":
                    async with s.post(
                        url + "/command",
                        headers=headers[i],
                        json=dict(action="predict", id=ids[i % 5], run=runs[i % 5]),
                    ) as r:
                        z = await r.json()
                        data["ok"] = (
                            r.status == 200
                            and z["run"] == runs[i % 5]
                            and 0 <= z["probability"] <= 1
                        )
                else:
                    async with s.post(url + "/advance", headers=headers[i]) as r:
                        rev = (await r.json())["rev"]
                    with sqlite3.connect(db) as conn:
                        while tick() - t < 30000:
                            if conn.execute(
                                "SELECT 1 FROM analytical_views WHERE tenant='LAB-5' AND rev=?",
                                (rev,),
                            ).fetchone():
                                data["ok"] = True
                                break
                            await asyncio.sleep(0.025)
            except Exception:
                data["ok"] = False
            data["end_ms"] = max(t + 1, tick())
            if op == "write":
                data["projected_ms"] = data["end_ms"]
            return data

        if mix == 2:
            tasks = [asyncio.create_task(one(i, "predict")) for i in range(50)]
            tasks.append(asyncio.create_task(one(n, "write")))
        else:
            tasks = [asyncio.create_task(one(i, "dashboard")) for i in range(mix, n, 2)]
        await asyncio.sleep(0)
        if time.monotonic() >= start:
            raise RuntimeError("Generator not ready")
        await asyncio.sleep(start - time.monotonic())
        gate.set()
        return await asyncio.gather(*tasks)


def execute(n=5000, denial=False):
    if not 50 <= n <= 5000:
        raise ValueError("Invalid client count")
    with tempfile.TemporaryDirectory() as root:
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "LANG", "PYTHONPATH", "LD_LIBRARY_PATH")
        }
        env.update(
            MODE="demo",
            DB=root + "/trial.db",
            LAB_SIGNER=os.urandom(32).hex(),
            OPENBLAS_NUM_THREADS="1",
        )
        with socket.socket() as listener, socket.socket() as fast:
            fast.bind(("127.0.0.1", 0))
            fast.listen(1024)
            action_url = "http://127.0.0.1:" + str(fast.getsockname()[1])
            listener.bind(("127.0.0.1", 0))
            listener.listen(8192)
            url = "http://127.0.0.1:" + str(listener.getsockname()[1])
            worker = subprocess.Popen([sys.executable, "main.py", "analytics"], env=env)
            try:

                def launch(sock, workers):
                    return subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "gunicorn",
                            "--no-control-socket",
                            "--preload",
                            "--workers",
                            str(workers),
                            "--threads",
                            "4",
                            "--backlog",
                            "8192",
                            "-b",
                            "fd://" + str(sock.fileno()),
                            "checks.lab_concurrency:server()",
                        ],
                        env=env,
                        pass_fds=(sock.fileno(),),
                    )

                gun = launch(listener, 4)
                other = None
                try:
                    other = launch(fast, 2)
                    from concurrent.futures import ProcessPoolExecutor
                    from multiprocessing import get_context

                    rows = []
                    with ProcessPoolExecutor(
                        max_workers=3, mp_context=get_context("spawn")
                    ) as pool:
                        for i in range(3):
                            begin = time.monotonic() + 3
                            first, second, mixed = [
                                pool.submit(
                                    drive,
                                    action_url if mix == 2 else url,
                                    env["DB"],
                                    env["LAB_SIGNER"],
                                    i,
                                    n,
                                    mix,
                                    begin + (0.12 if mix == 2 else 0),
                                    denial,
                                )
                                for mix in range(3)
                            ]
                            dashboard = first.result() + second.result()
                            extra = mixed.result()
                            if min(e["start_ms"] for e in extra) >= max(
                                e["end_ms"] for e in dashboard
                            ):
                                raise RuntimeError("No workload overlap")
                            rows.append(aggregate(dashboard + extra)[0])
                finally:
                    if other:
                        other.terminate()
                        other.wait(timeout=30)
                    gun.terminate()
                    gun.wait(timeout=30)
            finally:
                worker.terminate()
                worker.wait(timeout=30)
    for r in rows:
        r["passed"] = (
            r["errors"] == 0
            and r["users"] >= 5000
            and r["prediction_p95_ms"] < 500
            and r["event_ms"] < 5000
            and r["dashboard_p95_ms"] < 2000
        )
    return dict(
        synthetic=True,
        production_approved=False,
        identity="Local signed test principals",
        predictor="Pre-filing denial" if denial else "Payment",
        runs=rows,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--denial", action="store_true")
    report = execute(denial=parser.parse_args().denial)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if all(r["passed"] for r in report["runs"]) else 2)
