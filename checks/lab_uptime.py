"""Check a closed 30-day UTC window of externally measured outage seconds."""

import argparse, json, time

WINDOW = 30 * 86400


def summarize(rows, now=None):
    now = time.time() if now is None else now
    start = None
    totals = {"core_down": 0, "analytics_down": 0}
    count = 0
    for row in rows:
        if set(row) != {"minute", *totals} or any(
            type(x) is not int for x in row.values()
        ):
            raise ValueError(
                "Expected UTC epoch minute start and integer downtime seconds"
            )
        if start is None:
            start = row["minute"]
            if start < 0 or start % 86400 or start + WINDOW > now:
                raise ValueError("Expected a closed window starting at midnight UTC")
        if row["minute"] != start + 60 * count or count >= WINDOW // 60:
            raise ValueError("Missing, duplicate or unordered minute")
        for k in totals:
            if not 0 <= row[k] <= 60:
                raise ValueError("Invalid downtime")
            totals[k] += row[k]
        count += 1
    if count != WINDOW // 60:
        raise ValueError("Expected 30 complete days")
    return dict(
        start=start,
        end_exclusive=start + WINDOW,
        observed_seconds=WINDOW,
        production_approved=False,
        **totals,
        core_pass=totals["core_down"] * 10000 <= WINDOW,
        analytics_pass=totals["analytics_down"] * 10000 <= 5 * WINDOW
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("minutes", type=argparse.FileType("r"))
    report = summarize(json.loads(line) for line in parser.parse_args().minutes)
    print(json.dumps(report))
    raise SystemExit(0 if report["core_pass"] and report["analytics_pass"] else 2)
