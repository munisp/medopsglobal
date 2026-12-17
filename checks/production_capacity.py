"""Authenticated multi-tenant read load. Run only against an approved isolated target."""

import argparse, asyncio, hashlib, json, os, time
from pathlib import Path
import httpx


async def run(args):
    tokens = json.loads(os.environ["MEDOPS_LOAD_TOKENS"])
    if not isinstance(tokens, list) or len(tokens) < 3 or not all(isinstance(x, str) and len(x) > 20 for x in tokens):
        raise ValueError("MEDOPS_LOAD_TOKENS requires at least three authorized tenant tokens")
    deadline = time.monotonic() + args.duration
    wall_start = time.time()
    latencies = []
    statuses = {}
    failures = []
    lock = asyncio.Lock()

    async with httpx.AsyncClient(
        base_url=args.url.rstrip("/"), http2=True, timeout=httpx.Timeout(10, connect=4),
        limits=httpx.Limits(max_connections=args.users + 100, max_keepalive_connections=min(args.users, 1000)),
        follow_redirects=False,
    ) as client:
        ready = await client.get("/ready")
        if ready.status_code != 200:
            raise ValueError("Target is not ready")
        async def worker(token):
            while time.monotonic() < deadline:
                started = time.monotonic()
                status = 0
                try:
                    response = await client.get("/api", headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
                    status = response.status_code
                    if status != 200:
                        raise RuntimeError("status")
                    payload = response.json()
                    if not isinstance(payload.get("rev"), int):
                        raise ValueError("contract")
                except Exception as exc:
                    async with lock:
                        failures.append(type(exc).__name__)
                elapsed = time.monotonic() - started
                async with lock:
                    latencies.append(elapsed)
                    statuses[status] = statuses.get(status, 0) + 1
        await asyncio.gather(*(worker(tokens[index % len(tokens)]) for index in range(args.users)))
    if not latencies:
        raise ValueError("No requests completed")
    ordered = sorted(latencies)
    percentile = lambda p: ordered[min(len(ordered) - 1, int(len(ordered) * p))]
    report = {
        "kind": "production-capacity", "target": args.url.rstrip("/"), "image": os.environ.get("IMAGE", ""),
        "start": int(wall_start), "end": int(time.time()), "duration_seconds": args.duration,
        "users": args.users, "tenants": len(tokens), "requests": len(latencies), "errors": len(failures),
        "status": {str(k): v for k, v in sorted(statuses.items())},
        "latency_seconds": {"p50": percentile(0.50), "p95": percentile(0.95), "p99": percentile(0.99), "max": max(ordered)},
        "failure_types": sorted(set(failures)),
    }
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
    report["source_digest"] = hashlib.sha256(canonical).hexdigest()
    Path(args.output).write_text(json.dumps(report, indent=2))
    print(json.dumps({"requests": report["requests"], "errors": report["errors"], "p95": report["latency_seconds"]["p95"]}))
    return report["errors"] == 0 and report["users"] >= 5000 and report["tenants"] >= 3 and report["latency_seconds"]["p95"] <= args.p95 and report["duration_seconds"] >= 300


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=os.getenv("PUBLIC_URL", ""))
    parser.add_argument("--users", type=int, default=5000)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--p95", type=float, default=2.0)
    parser.add_argument("--output", required=True)
    arguments = parser.parse_args()
    if not arguments.url.startswith("https://") or arguments.users < 1 or arguments.duration < 1:
        raise SystemExit("HTTPS target, positive users and duration required")
    raise SystemExit(0 if asyncio.run(run(arguments)) else 2)
