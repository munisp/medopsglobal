"""Offline transformation of approved inputs. Does not sign, publish or enable a release."""

import argparse, datetime as dt, json, math, hashlib, os
from pathlib import Path
from collections import Counter
from common import require
from readiness_ai import GATES, geography
from recovery_models import forecast


def directory(rows):
    out = {}
    for row in rows:
        require(
            set(row) == {"subject", "role"}
            and row["role"] in ("patient", "provider", "payer")
        )
        subject = row["subject"]
        require(
            isinstance(subject, str)
            and 0 < len(subject) <= 180
            and subject == subject.strip()
        )
        key = hashlib.sha256(subject.encode()).hexdigest()
        require(key not in out)
        out[key] = row["role"]
    require(out)
    return out


def aggregate(data):
    require(set(data) == {"cohort", "sites", "threshold_km", "points"})
    counts = Counter()
    seen = set()
    for key, lat, lon in data["points"]:
        require(
            isinstance(key, str)
            and key
            and key not in seen
            and all(type(x) in (int, float) for x in (lat, lon))
            and -90 <= lat < 90
            and -180 <= lon < 180
        )
        counts[math.floor(lat), math.floor(lon)] += 1
        seen.add(key)
    out = dict(
        cohort=data["cohort"],
        sites=data["sites"],
        threshold_km=data["threshold_km"],
        cells=[[a, b, c] for (a, b), c in counts.items() if c >= 11],
    )
    geography(out, {out["cohort"]: len(seen)})
    return out


def backtest(data):
    keys = sorted(data)
    prev = None
    for key in keys:
        d = dt.date.fromisoformat(key + "-01")
        require(
            d.isoformat()[:7] == key
            and type(data[key]) == int
            and d.replace(day=1) < dt.date.today().replace(day=1)
        )
        month = d.year * 12 + d.month
        require(prev is None or month == prev + 1)
        prev = month
    result = forecast([data[k] for k in keys[-36:]])
    return dict(result, through=keys[-1], passed=result["mae"] <= result["baseline"])


def inventory(folder):
    return {
        k: hashlib.sha256((folder / (k + ".json")).read_bytes()).hexdigest()
        for k in GATES
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "kind",
        choices=["portal-directory", "residential", "launch-evidence", "forecast"],
    )
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    if args.kind == "launch-evidence":
        data = inventory(args.source)
    else:
        data = {
            "portal-directory": directory,
            "residential": aggregate,
            "forecast": backtest,
        }[args.kind](json.loads(args.source.read_bytes()))
    if args.kind != "forecast":
        today = dt.datetime.now(dt.timezone.utc).date()
        data = dict(
            kind=args.kind,
            tenant=os.environ["AUTOMATION_TENANT"],
            image=os.environ["IMAGE"],
            owner="",
            reviewer="",
            approved=False,
            issued=str(today),
            expires=str(today + dt.timedelta(days=30)),
            data=data,
        )
    os.umask(0o077)
    with args.output.open("x") as f:
        json.dump(data, f, sort_keys=True, allow_nan=False)
    if args.kind == "forecast" and not data["passed"]:
        raise SystemExit(2)
