"""MedOps IQ Simulation Lab. Synthetic experiments can never grant release approval."""

import argparse, json, time, os, hashlib
from pathlib import Path
from flask import jsonify, request, abort
from common import require
from cms_v28 import digest
from lab_config import parameters, PRESETS, FIELDS
from lab_market import simulate, commercial
import lab_engines as engines

VERSION = "lab-3"
NAMES = [
    "Healthcare market",
    "Payers",
    "Clearinghouse",
    "Regulatory",
    "Clinical review",
    "Financial forecast",
    "Workload",
    "Recovery",
    "Agent evaluation",
    "Company operations",
]


def targets(data):
    m, r, x, reg, clinical, fin, w, rec, agents, ops = [data[k] for k in NAMES]
    n = m["claims"]
    out = []

    def check(name, v, op, limit, scope, unit=""):
        verdict = (
            None
            if v is None
            else {"=": v == limit, "<": v < limit, "≤": v <= limit, "≥": v >= limit}[op]
        )
        out.append(
            dict(
                name=name,
                value=v,
                target=f"{op} {limit}{unit}",
                unit=unit,
                scope=scope,
                status="Untested" if verdict is None else "Pass" if verdict else "Fail",
            )
        )

    def pct(a, b):
        return (a * 100 / b) if b else None

    def rate(label, a, b, op, limit, scope="Market"):
        check(label, pct(a, b), op, limit, scope, "%")

    rate("First-pass clean claims", n - r["rejected"], n, "≥", 98)
    rate("Preventable denials", r["preventable"], n, "≤", 3)
    rate(
        "Payment posting accuracy",
        r["payments"] - r["posting_errors"],
        r["payments"],
        "≥",
        99.95,
    )
    rate(
        "Financial reconciliation",
        r["posted_cents"] + r["unpaid_cents"],
        r["allowed_cents"],
        "=",
        100,
    )
    check("Duplicate postings", rec["duplicate_posts"], "=", 0, "Replay")
    check("Unauthorized submissions", x["unauthorized"], "=", 0, "Loopback")
    check("Missed filing deadlines", r["late"], "=", 0, "Market")
    rate("Denial precision", r["tp"], r["tp"] + r["fp"], "≥", 90, "Holdout")
    rate("Denial recall", r["tp"], r["tp"] + r["fn"], "≥", 95, "Holdout")
    check("Unsupported coding changes", agents["changes"], "=", 0, "Agent replay")
    runs = w.get("trials", [])
    for name, key, limit in [
        ("Dashboard p95", "dashboard5000", 2000),
        ("Prediction p95", "predict50", 500),
        ("Event processing", "event_ms", 5000),
    ]:
        values = [t[key] if key == "event_ms" else t[key]["p95_ms"] for t in runs]
        measured = max(values) if len(values) >= 3 else None
        check(name, measured, "<", limit, "Worst loopback trial", " ms")
        if runs and key != "event_ms" and any(t[key]["errors"] for t in runs):
            out[-1]["status"] = "Fail"
    for key, label, minimum in [
        ("core_down", "Core availability", 99.99),
        ("analytics_down", "Analytics availability", 99.95),
    ]:
        rate(label, 2592000 - rec[key], 2592000, "≥", minimum, "Scenario clock")
    check("Recovery point", rec["rpo"], "≤", 300, "Scenario clock", " s")
    check("Recovery time", rec["rto"], "≤", 1800, "Scenario clock", " s")
    # Verify range coverage, order and chained digests, including partial final shards.
    chain = hashlib.sha256()
    count = 0
    for b in m["audit"]:
        if (
            b["year"] != count // m["members"]
            or b["first"] != count % m["members"]
            or b["visits"] != 10
        ):
            break
        chain.update(bytes.fromhex(digest(b)))
        count += b["members"]
    rate(
        "Audit traceability",
        count * 10 if chain.hexdigest() == m["claim_chain"] else 0,
        n,
        "=",
        100,
        "Batch coverage",
    )
    rate("Eligible workflow automation", r["automated"], r["eligible"], "≥", 90)
    return out


def workload(p, runs):
    # Virtual sessions, separate from actual latency observations.
    import numpy as np

    rng = np.random.default_rng(p["seed"])
    users = p["virtual_users"]
    arrivals = rng.integers(0, 60, users)
    ops = rng.choice(["dashboard", "predict", "write"], users, p=[0.80, 0.15, 0.05])
    # One simultaneous operation per virtual user on a bounded synthetic worker pool.
    import heapq

    pool = [0] * 64
    model = {"dashboard": 4, "predict": 15, "write": 35}
    completion = []
    for task in ops:
        end = pool[0] + model[task]
        heapq.heapreplace(pool, end)
        completion.append(end)
    return dict(
        simultaneous_burst=dict(
            workers=len(pool),
            service_ms=model,
            p95_ms=int(np.percentile(completion, 95)),
            drained_ms=max(completion),
        ),
        virtual_users=users,
        peak_second=int(np.bincount(arrivals).max()),
        mix={k: int((ops == k).sum()) for k in ("dashboard", "predict", "write")},
        trials=runs,
    )


def run(inputs, measurements=None):
    p = parameters(inputs)
    market, payer, sample = simulate(p)
    import lab_revenue

    payer["cycle"] = lab_revenue.rehearse(sample, p)
    plan, clinic = engines.clinical(p)
    operations = commercial(p)
    twin = engines.cash(p, market, payer)
    data = dict(
        zip(
            NAMES,
            [
                market,
                payer,
                engines.clearing(sample),
                engines.regulator(),
                clinic,
                twin,
                workload(p, measurements or []),
                engines.recovery(p, sample),
                engines.agents(sample, plan),
                operations,
            ],
            strict=True,
        )
    )
    checks = targets(data)
    result = dict(
        version=VERSION,
        synthetic=True,
        production_approved=False,
        inputs=p,
        engines=data,
        checks=checks,
    )
    return dict(result, run=digest(result))


def install(app, db, identity, products, *, payer=False):
    # Keep all synthetic reports separate from operational and release evidence.
    @app.route("/simulation", methods=["GET", "POST"])
    def lab():
        tenant, actor, roles = identity()
        if payer:
            if not set(roles) & {"sponsor","director","compliance"}:abort(403)
        elif "admin" not in roles or "Revenue" not in products(tenant):
            abort(403)
        if request.method == "GET":
            with db() as q:
                rows = q(
                    "SELECT body FROM lab_runs WHERE tenant=? ORDER BY created DESC LIMIT 10",
                    (tenant,),
                ).fetchall()
            return jsonify(
                fields=FIELDS,
                presets=PRESETS,
                history=[json.loads(row[0]) for row in rows],
            )
        try:
            raw = request.get_json()
            p = parameters(raw, web=True)
        except (ValueError, TypeError):
            abort(422)
        result = run(p)
        with db() as q:
            q(
                "INSERT INTO lab_runs VALUES(?,?,?,?,?) ON CONFLICT(tenant,run) DO UPDATE SET created=excluded.created,actor=excluded.actor,body=excluded.body",
                (
                    tenant,
                    result["run"],
                    actor,
                    time.time(),
                    json.dumps(result, allow_nan=False),
                ),
            )
            q(
                "DELETE FROM lab_runs WHERE tenant=? AND run NOT IN (SELECT run FROM lab_runs WHERE tenant=? ORDER BY created DESC LIMIT 10)",
                (tenant, tenant),
            )
        return jsonify(result)


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS lab_runs(tenant TEXT,run TEXT,actor TEXT,created DOUBLE PRECISION,body TEXT,PRIMARY KEY(tenant,run))"
    )


if __name__ == "__main__":
    os.umask(0o077)
    cmd = argparse.ArgumentParser()
    cmd.add_argument("output", type=Path)
    cmd.add_argument("--preset", choices=list(PRESETS), default="Baseline")
    cmd.add_argument("--config", type=Path)
    cmd.add_argument("--evidence", type=Path, help="Local aggregate reference JSON")
    cmd.add_argument("--idss", type=Path, help="Approved MY 2026 IDSS archive")
    cmd.add_argument(
        "--payer-acceptance", type=Path, help="Authorized route and evidence folder"
    )
    cmd.add_argument("--size", choices=["Preview", "Practice", "Enterprise"])
    cmd.add_argument(
        "--benchmark",
        action="store_true",
        help="Run three isolated localhost dashboard and prediction trials",
    )
    args = cmd.parse_args()
    if args.output.exists():
        cmd.error("Use a new output path")
    p = dict(PRESETS[args.preset])
    if args.config:
        p.update(json.loads(args.config.read_bytes()))
    if args.size:
        p["size"] = args.size
    import lab_evidence

    evidence = json.loads(args.evidence.read_bytes()) if args.evidence else None
    if evidence and "sales" in evidence:
        p.update(lab_evidence.sales(evidence["sales"])["calibrated"])
    p = parameters(p)
    runs = []
    if args.benchmark:
        from checks.analytics_load import bench

        for i in range(3):
            bench(5000, runs)
    result = run(p, runs)
    if args.payer_acceptance:
        import certification, datetime

        records = certification.collect(
            args.payer_acceptance, datetime.datetime.now(datetime.timezone.utc).date()
        )
        result["engines"]["Payers"]["verified_artifacts"] = {
            k: len(v["artifacts"]) for k, v in records.items()
        }
    result = lab_evidence.attach(
        result, evidence, args.idss.read_bytes() if args.idss else None
    )
    with args.output.open("x") as f:
        json.dump(result, f, allow_nan=False, indent=2)
    print(json.dumps({x["name"]: x["status"] for x in result["checks"]}))
