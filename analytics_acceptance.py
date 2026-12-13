"""Release evidence for advanced analytics. No production signing keys required."""

import datetime as dt, math, os, json
from common import require
from cms_v28 import digest
import readiness_ai, iq_outcomes as outcomes, analytic_lab as lab


def actual(value, limit):
    require(type(value) in (int, float) and 0 <= value < limit)


def service(report, day):
    require(
        report["synthetic"] is False
        and report["authenticated"] is True
        and report["failover_verified"] is True
    )
    end = dt.date.fromisoformat(report["end"])
    require(0 <= (day - end).days <= 1 and len(report["days"]) == 30)
    for i, r in enumerate(report["days"]):
        require(dt.date.fromisoformat(r["date"]) == end - dt.timedelta(days=29 - i))
        require(r["observed_seconds"] == 86400)
        for k in ("core_down", "analytics_down"):
            actual(r[k], 86401)
    for k, bps in [("core_down", 1), ("analytics_down", 5)]:
        require(sum(r[k] for r in report["days"]) * 10000 <= 30 * 86400 * bps)
    require(
        len(report["runs"]) >= 3
        and len({r["id"] for r in report["runs"]}) == len(report["runs"])
    )
    for r in report["runs"]:
        require(
            r["id"]
            and r["users"] >= 5000
            and r["tenants"] >= 2
            and r["errors"] == 0
            and r["predictions"] >= 50
            and r["writes"] > 0
        )
        for key, limit in [
            ("dashboard_p95_ms", 2000),
            ("prediction_p95_ms", 500),
            ("event_ms", 5000),
        ]:
            actual(r[key], limit)


def qualification(data, day):
    c = data["calibration"]
    require(
        c["model"] == digest(data["twin"])
        and c["holdout"] >= 3
        and dt.date.fromisoformat(c["end"]) <= day
    )
    lab.cashflow(data["twin"])
    for k in ("net_cents", "backlog"):
        r = c[k]
        require(
            r["accepted"] is True
            and 0 <= r["mae"] <= r["baseline_mae"]
            and type(r["offset"]) is int
        )
    require(
        data["comparison"]
        and all(
            x["n"] >= 100 and 0 <= x["brier"] < x["baseline"] <= 1
            for x in data["comparison"]
        )
    )
    require(
        data["peers"]
        and all(
            p["organizations"] >= 3
            and p["n"] >= 11
            and 0 <= p["paid"] <= p["billed"]
            and p["billed"] > 0
            for p in data["peers"]
        )
    )
    t = data["trajectory"]
    outcomes.project(t["model"], t["initial"], 1)
    model = data["federation"]
    require(
        model["protocol"] == "masked-v1"
        and model["sites"] >= 3
        and model["model"] == lab.VERSION
        and digest(model["weights"]) == model["version"]
        and len(model["weights"]) == 5
        and all(math.isfinite(w) and abs(w) <= 20 for w in model["weights"])
    )
    for key in ("validation", "monitor"):
        v = model[key]
        require(v["pairs"] >= 100 and 0 <= v["brier"] < v["baseline"] <= 1)
    for k in (model["round"], model["transcript"], data["source_digest"]):
        require(len(bytes.fromhex(k)) == 32)


def check(tenant, day):
    try:
        data = readiness_ai.signed("command-inputs", tenant, day)
        evidence = readiness_ai.signed("analytics-acceptance", tenant, day)
        require(evidence["inputs"] == digest(data) and data["synthetic"] is False)
    except Exception:
        return ["Missing or mismatched signed analytics evidence"]
    issues = []
    for key in (
        "clinical_review",
        "data_rights",
        "national_benchmark",
        "federation_review",
        "independent_holdout",
    ):
        if not isinstance(evidence.get(key), str) or not evidence[key].strip():
            issues.append("Missing analytics review reference for " + key)
    for name, fn, arg in [
        ("service measurements", service, evidence),
        ("model qualification", qualification, data),
    ]:
        try:
            fn(arg, day)
        except Exception:
            issues.append("Failed analytics " + name)
    return issues


if __name__ == "__main__":
    issues = check(
        os.getenv("AUTOMATION_TENANT", ""), dt.datetime.now(dt.timezone.utc).date()
    )
    print(json.dumps(dict(issues=issues)))
    raise SystemExit(2 if issues else 0)
