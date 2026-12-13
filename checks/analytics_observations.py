"""Summarize isolated load-test telemetry locally. No targets, network traffic or credentials."""

import math, json, argparse, os
from pathlib import Path
from collections import defaultdict
from common import require


def aggregate(rows):
    groups = defaultdict(list)
    for row in rows:
        require(
            row["run"]
            and row["authenticated"] is True
            and row["user"]
            and row["tenant"]
        )
        require(row["operation"] in ("dashboard", "predict", "write"))
        require(
            type(row["ok"]) is bool
            and all(type(row[k]) is int for k in ("start_ms", "end_ms"))
            and 0 <= row["start_ms"] < row["end_ms"]
        )
        groups[row["run"]].append(row)
    result = []
    for name, events in groups.items():
        changes = []
        times = defaultdict(list)
        lags = []
        for e in events:
            op = e["operation"]
            times[op].append(e["end_ms"] - e["start_ms"])
            if op == "dashboard":
                for point, delta in [("start_ms", 1), ("end_ms", -1)]:
                    changes.append((e[point], delta, e["tenant"], e["user"]))
            elif op == "write":
                lag = e["projected_ms"] - e["start_ms"]
                require(type(lag) is int and lag >= 0)
                lags.append(lag)
        active = defaultdict(int)
        tenants = defaultdict(int)
        best = (0, 0)
        for stamp, delta, tenant, user in sorted(changes):
            k = (tenant, user)
            active[k] += delta
            tenants[tenant] += delta
            if not active[k]:
                del active[k]
            if not tenants[tenant]:
                del tenants[tenant]
            best = max(best, (len(active), len(tenants)))

        def p95(v):
            require(v)
            return sorted(v)[math.ceil(len(v) * 0.95) - 1]

        require(lags)
        result.append(
            dict(
                id=name,
                users=best[0],
                tenants=best[1],
                errors=sum(not e["ok"] for e in events),
                predictions=len(times["predict"]),
                writes=len(lags),
                event_ms=max(lags),
                dashboard_p95_ms=p95(times["dashboard"]),
                prediction_p95_ms=p95(times["predict"]),
            )
        )
    return result


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("events", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    with a.events.open() as f:
        records = aggregate(json.loads(line) for line in f)
    with a.output.open("x") as f:
        json.dump(records, f, indent=2)
