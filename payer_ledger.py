"""Apply independently signed settlement attestations. Never initiate movement of funds."""

import base64, datetime as dt, json, os, re
from common import require
from cms_v28 import digest
from payer_origin import signed


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS iq_postings(tenant TEXT,event TEXT,plan TEXT,month TEXT,seq INTEGER,body TEXT,PRIMARY KEY(tenant,event),UNIQUE(tenant,plan,month,seq))"
    )


def summary(s, entries):
    gross = s["total_cents"]
    paid = credits = refunded = 0
    unrefunded = {}
    for e in entries:
        amount = e["amount_cents"]
        require(type(amount) == int and 0 < amount <= gross)
        if e["kind"] == "payment":
            unrefunded[e["event"]] = amount
            paid += amount
        elif e["kind"] == "credit":
            credits += amount
        elif e["kind"] == "refund":
            require(unrefunded.get(e.get("original"), 0) >= amount)
            unrefunded[e["original"]] -= amount
            refunded += amount
        else:
            raise ValueError()
        require(0 <= paid - refunded <= gross - credits)
    balance = gross - credits - paid + refunded
    return dict(
        invoice=digest(s),
        received_cents=paid,
        credit_cents=credits,
        refunded_cents=refunded,
        balance_cents=balance,
        state="Settled" if balance == 0 else "Open" if not entries else "Partial",
        sequence=len(entries),
    )


def record(q, key, packet, actor, t, reconcile):
    tenant, plan, month = key
    public = base64.b64decode(os.environ["IQ_SETTLEMENT_KEY"], validate=True)
    require(
        all(
            public != base64.b64decode(os.environ[k], validate=True)
            for k in ("IQ_RECEIPT_KEY", "IQ_STEWARD_KEY")
            if os.getenv(k)
        )
    )
    r = signed(packet, "IQ_SETTLEMENT_KEY")
    require(
        r["type"] == "iq-posting-v1"
        and (r["tenant"], r["plan"], r["month"]) == key
        and r["currency"] == "USD"
    )
    require(r["day"] == dt.date.fromisoformat(r["day"]).isoformat())
    require(
        set(r)
        == set(
            "type kind tenant plan month currency event seq day amount_cents invoice original".split()
        )
    )
    require(r["kind"] == "refund" or r["original"] is None)
    require(re.fullmatch("[a-f0-9]{64}", r["event"]) and type(r["seq"]) == int)
    row = q(
        "SELECT body FROM iq_invoices WHERE tenant=? AND plan=? AND month=? FOR UPDATE",
        key,
    ).fetchone()
    require(row)
    inv = json.loads(row[0])
    s = reconcile(q, key, inv, t)
    require(
        inv["actor"] != actor
        and digest(s) == r["invoice"]
        and s["issued"] <= dt.date.fromisoformat(r["day"]).isoformat() <= str(t)
    )
    events = read(q, key)
    if any(x["event"] == r["event"] for x in events):
        require(any(x == r for x in events))
        return summary(s, events)
    require(
        r["seq"] == len(events) + 1 and (not events or r["day"] >= events[-1]["day"])
    )
    result = summary(s, events + [r])
    saved = q(
        "INSERT INTO iq_postings VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
        (
            tenant,
            r["event"],
            plan,
            month,
            r["seq"],
            json.dumps(dict(packet=packet, actor=actor)),
        ),
    )
    require(saved.rowcount == 1)
    return result


def read(q, key):
    rows = q(
        "SELECT body FROM iq_postings WHERE tenant=? AND plan=? AND month=? ORDER BY seq",
        key,
    ).fetchall()
    results = []
    for n, row in enumerate(rows, 1):
        r = signed(json.loads(row[0])["packet"], "IQ_SETTLEMENT_KEY")
        require((r["tenant"], r["plan"], r["month"]) == key and r["seq"] == n)
        results.append(r)
    return results
