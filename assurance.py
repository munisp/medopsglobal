"""Prospective validation, independent comparison data and dispatch controls."""

import os, json, base64, datetime as dt
from collections import Counter
from common import require, text
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS dispatch_controls (tenant TEXT PRIMARY KEY, paused INTEGER, actor TEXT, ticket TEXT)"
    )


def paused(q, tenant):
    row = q("SELECT paused FROM dispatch_controls WHERE tenant=?", (tenant,)).fetchone()
    return bool(row and row[0])


def control(q, tenant, s, p, actor, live):
    stop = text(p, "mode") == "Pause"
    require(p["mode"] in ("Pause", "Resume"))
    old = q(
        "SELECT paused,actor FROM dispatch_controls WHERE tenant=?", (tenant,)
    ).fetchone()
    require(stop != bool(old and old[0]), "Refresh dispatch status")
    require(
        stop or not live or old[1] != actor, "Resume requires a different administrator"
    )
    q(
        """INSERT INTO dispatch_controls VALUES(?,?,?,?) ON CONFLICT(tenant) DO UPDATE SET
        paused=excluded.paused,actor=excluded.actor,ticket=excluded.ticket""",
        (tenant, int(stop), actor, text(p, "ticket")),
    )
    s["paused"] = stop


def settled(s, before):
    for row in s.get("screens", []):
        f = row.get("forecast")
        if f and row.get("outcome") and f["day"] < row["decided"] < str(before):
            yield f, int(row["outcome"] == "Denied")


def forecast(s, r, t):
    # Preserve one score before the service, never overwrite it after review.
    if "forecast" in r or not r.get("risk") or r["service"] < str(t):
        return
    raw = r["risk"]["score"]
    bucket = min(raw // 20, 4)
    previous = [y for f, y in settled(s, t) if f["bucket"] == bucket]
    adjusted = round(100 * (sum(previous) + 10 * raw / 100) / (len(previous) + 10), 2)
    r["forecast"] = dict(
        day=str(t), raw=raw, adjusted=adjusted, bucket=bucket, prior=len(previous)
    )


def report(s, t):
    obs = list(settled(s, t + dt.timedelta(days=1)))
    n = len(obs)
    positives = sum(y for _, y in obs)
    flagged = sum(f["raw"] >= 70 for f, y in obs)
    hits = sum(y for f, y in obs if f["raw"] >= 70)
    ratio = lambda a, b: round(a / b, 4) if b else None
    scores = {
        key: ratio(sum((f[key] / 100 - y) ** 2 for f, y in obs), n)
        for key in ("raw", "adjusted")
    }
    bins = []
    for i in range(5):
        group = [(f, y) for f, y in obs if f["bucket"] == i]
        if group:
            bins.append(
                dict(
                    band=f"{20*i}–{20*i+19 if i<4 else 100}",
                    n=len(group),
                    predicted=ratio(sum(f["raw"] for f, y in group), 100 * len(group)),
                    actual=ratio(sum(y for f, y in group), len(group)),
                )
            )
    drift = None
    recent = [y for f, y in obs if f["day"] >= str(t - dt.timedelta(days=30))]
    if len(recent) >= 30 and n - len(recent) >= 30:
        drift = round(
            sum(recent) / len(recent) - (positives - sum(recent)) / (n - len(recent)), 4
        )
    queue = Counter(
        x["state"]
        for r in s["items"] + s.get("screens", [])
        for x in r.get("requests", [])
    )
    return dict(
        paused=s.get("paused", False),
        cases=n,
        denied=positives,
        precision=ratio(hits, flagged),
        recall=ratio(hits, positives),
        false_negatives=positives - hits,
        false_positives=flagged - hits,
        brier=scores,
        bands=bins,
        drift=drift,
        partner=queue,
        unscored=len(s.get("screens", []))
        - sum("forecast" in x for x in s.get("screens", [])),
        peer=[x for x in s.get("peer", []) if x["expires"] > str(t)],
    )


def import_peer(s, p, t, tenant):
    # Only a named independent authority may publish a fixed, pre-aggregated cohort.
    try:
        packet = json.loads(text(p, "packet", 50000))
        raw = base64.b64decode(packet["payload"], validate=True)
        Ed25519PublicKey.from_public_bytes(
            base64.b64decode(os.environ["MEDOPS_PEER_KEY"], validate=True)
        ).verify(base64.b64decode(packet["signature"], validate=True), raw)
        data = json.loads(raw)
        require(
            data["audience"] == tenant
            and data["metric"] == "net_recovery_90d"
            and data["approved"] is True
        )
        end = dt.date.fromisoformat(data["end"])
        expiry = dt.date.fromisoformat(data["expires"])
        require(end <= t < expiry <= end + dt.timedelta(days=366))
        require(
            data["specialty"]
            in ("Physical therapy", "Orthopedics", "Rehabilitation", "Sports medicine")
        )
        require(
            all(type(data[k]) is int for k in ("organizations", "cases", "rate_bps"))
        )
        require(
            data["organizations"] >= 5
            and data["cases"] >= 100
            and 0 <= data["rate_bps"] <= 10000
        )
        require(
            not any(
                x["specialty"] == data["specialty"] and x["end"] == str(end)
                for x in s.get("peer", [])
            )
        )
        s.setdefault("peer", []).append(
            {
                k: data[k]
                for k in (
                    "specialty",
                    "end",
                    "expires",
                    "organizations",
                    "cases",
                    "rate_bps",
                )
            }
        )
    except Exception:
        raise ValueError(
            "Unapproved, duplicate, expired or undersized peer cohort"
        ) from None
