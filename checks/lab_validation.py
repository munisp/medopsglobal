"""Combine a verified enterprise run with separate localhost rehearsals."""

import argparse, json
from pathlib import Path
from checks.lab_report import verified
from common import require
from lab_review import holdout


def summarize(screen, load, drill):
    report = verified(screen, "Eligibility screening")
    pay = report["payer"]
    control = pay["comparison"]
    require(control["tp"] + control["fn"] == pay["tp"] + pay["fn"])
    require(load["synthetic"] is True and drill["synthetic"] is True)
    require(
        load["production_approved"] is False and drill["production_approved"] is False
    )
    trials = load["runs"]
    require(len(trials) >= 3 and len(set(r["id"] for r in trials)) == len(trials))
    for r in trials:
        require(
            r["users"] >= 5000
            and r["tenants"] >= 5
            and r["predictions"] >= 50
            and r["writes"] >= 1
        )
    metrics = {
        "Dashboard p95": "dashboard_p95_ms",
        "Prediction p95": "prediction_p95_ms",
        "Event processing": "event_ms",
    }
    checks = report["checks"]
    for check in checks:
        if check["name"] in metrics:
            key = metrics[check["name"]]
            limit = {
                "dashboard_p95_ms": 2000,
                "prediction_p95_ms": 500,
                "event_ms": 5000,
            }[key]
            value = max(r[key] for r in trials)
            check.update(
                value=value,
                status=(
                    "Pass"
                    if value < limit and not any(r["errors"] for r in trials)
                    else "Fail"
                ),
                source="Worst local mixed trial",
            )
    return dict(
        synthetic=True,
        production_approved=False,
        run=report["run"],
        market=report["market"],
        payer=pay,
        checks=checks,
        regulatory=report["regulatory"],
        clinical_holdout=holdout(),
        mixed=load,
        postgres=drill,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("screen", "load", "drill"):
        p.add_argument(k, type=Path)
    a = p.parse_args()
    result = summarize(
        a.screen, json.loads(a.load.read_bytes()), json.loads(a.drill.read_bytes())
    )
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(
        0
        if all(x["status"] == "Pass" for x in result["checks"])
        and result["postgres"]["lost"] == 0
        and result["postgres"]["within_1800s"]
        else 2
    )
