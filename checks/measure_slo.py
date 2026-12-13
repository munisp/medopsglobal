"""Independent monitor. Collect from outside the application, then review/sign offline."""

import argparse, csv, hashlib, json, sqlite3, time
from urllib.parse import urlsplit
import requests
import reliability as rel
from common import require


def probe(db, target, now):
    u = urlsplit(target)
    require(
        u.scheme == "https"
        and u.hostname
        and not (u.username or u.password or u.fragment or u.query)
    )
    ready = False
    try:
        with requests.get(
            target.rstrip("/") + "/ready", timeout=(3, 6), allow_redirects=False
        ) as r:
            ready = r.status_code == 200 and r.json().get("ok") is True
    except (requests.RequestException, ValueError, AttributeError):
        pass
    db.execute(
        "CREATE TABLE IF NOT EXISTS observations(target TEXT,minute INTEGER,ready INTEGER,PRIMARY KEY(target,minute))"
    )
    db.execute(
        """INSERT INTO observations VALUES(?,?,?) ON CONFLICT(target,minute)
        DO UPDATE SET ready=min(observations.ready,excluded.ready)""",
        (target, now - now % 60, int(ready)),
    )
    db.commit()
    return ready


def compile_window(db, target, manifest, transactions, predictions):
    manifest = dict(manifest)
    require(manifest["target"] == target)
    end = manifest["end"]
    start = end - rel.WINDOW
    samples = [
        dict(minute=stamp, ready=str(ok))
        for stamp, ok in db.execute(
            "SELECT minute,ready FROM observations WHERE target=? AND minute>=? AND minute<? ORDER BY minute",
            (target, start, end),
        )
    ]

    def checked(rows):
        keys = set()
        for x in rows:
            require(
                x["id"] and x["id"] not in keys and start <= int(x["at"]) < end,
                "Missing, duplicate or out-of-window observation",
            )
            keys.add(x["id"])
            require(
                x["tenant"] == manifest["tenant"]
                and x["phase"] in ("shadow", "supervised", "exception")
                and (manifest["phase"] == "mixed" or x["phase"] == manifest["phase"])
            )

    checked(transactions)
    checked(predictions)
    totals = dict.fromkeys(("incorrect", "tp", "fp", "fn", *rel.ZERO), 0)
    for row in transactions:
        for k in ("incorrect", *rel.ZERO):
            require(row[k] in ("0", "1"))
            totals[k] += int(row[k])
    for row in predictions:
        require(
            row["denied"] in ("0", "1")
            and 0 <= int(row["score"]) <= 100
            and int(row["forecast_at"]) < int(row["at"])
        )
        flagged = int(row["score"]) >= 70
        if row["denied"] == "1":
            totals["tp" if flagged else "fn"] += 1
        elif flagged:
            totals["fp"] += 1
    recovery = manifest.pop("restore")
    require(
        start
        <= recovery["last_recovered"]
        <= recovery["incident"]
        <= recovery["operational"]
        <= end
    )
    totals.update(
        rpo=recovery["incident"] - recovery["last_recovered"],
        rto=recovery["operational"] - recovery["incident"],
        restore_at=recovery["operational"],
        transactions=len(transactions),
    )
    digest = hashlib.sha256(
        json.dumps(
            [target, manifest, samples, transactions, predictions, recovery],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    payload = rel.aggregate(samples, dict(manifest, **totals, source_digest=digest))
    return payload


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("action", choices=("probe", "compile"))
    a.add_argument("database")
    a.add_argument("target")
    a.add_argument("--manifest")
    a.add_argument("--transactions")
    a.add_argument("--predictions")
    opt = a.parse_args()
    with sqlite3.connect(opt.database) as db:
        if opt.action == "probe":
            raise SystemExit(0 if probe(db, opt.target, int(time.time())) else 2)
        with open(opt.manifest) as m, open(opt.transactions, newline="") as t, open(
            opt.predictions, newline=""
        ) as p:
            doc = compile_window(
                db,
                opt.target,
                json.load(m),
                list(csv.DictReader(t)),
                list(csv.DictReader(p)),
            )
        print(json.dumps(doc, sort_keys=True))
