"""Signed correction history and direct one-to-one cash settlement matching."""

import base64, datetime as dt, json, os, re
from common import require
from cms_v28 import digest
from payer_origin import signed
from payer_population import validate
import payer_ledger


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS iq_revisions(tenant TEXT, plan TEXT, month TEXT, measure TEXT, prior TEXT, body TEXT, PRIMARY KEY(tenant,plan,month,measure,prior))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS iq_bank(tenant TEXT,plan TEXT,month TEXT,event TEXT,reference TEXT,body TEXT,PRIMARY KEY(tenant,event),UNIQUE(tenant,reference))"
    )


def source(payload):
    value = signed(payload["packet"])
    if value["kind"] == "iq-correction-v1":
        require(value["previous"] == payload["previous"])
        value = value["report"]
    validate(value)
    require(digest(value) == digest(payload["report"]))
    return value


def correct(q, key, packet, actor, t):
    r = signed(packet)
    require(
        set(r) == {"kind", "issued", "previous", "report", "reason"}
        and r["kind"] == "iq-correction-v1"
    )
    require(
        re.fullmatch("[a-f0-9]{64}", r["reason"])
        and dt.date.fromisoformat(r["issued"]) <= t
    )
    report = r["report"]
    validate(report)
    require(tuple(report[k] for k in ("tenant", "plan", "month", "measure")) == key)
    q("SELECT pg_advisory_xact_lock(hashtext(?))", (digest(key[:3]),))
    require(
        not q(
            "SELECT 1 FROM iq_invoices WHERE tenant=? AND plan=? AND month=?", key[:3]
        ).fetchone()
    )
    peers = q(
        "SELECT actor,body,measure FROM iq_months WHERE tenant=? AND plan=? AND month=? FOR UPDATE",
        key[:3],
    ).fetchall()
    prior = None
    for owner, body, measure in peers:
        old = source(json.loads(body))
        if measure == key[3]:
            require(digest(old) == r["previous"] and old["input"] != report["input"])
            require(all(report[k] == old[k] for k in ("version", "classification")))
            prior = dict(
                owner=owner,
                previous=json.loads(body),
                replacement=packet,
                actor=actor,
                day=str(t),
            )
        else:
            require(
                all(
                    report["totals"][k] == old["totals"][k]
                    for k in (
                        "members",
                        "prior_raf",
                        "current_raf",
                        "allowed_cents",
                        "paid_cents",
                    )
                )
            )
    require(
        prior
        and not q(
            "SELECT 1 FROM iq_revisions WHERE tenant=? AND plan=? AND month=? AND measure=? AND prior=?",
            (*key, digest(report)),
        ).fetchone()
    )
    q(
        "INSERT INTO iq_revisions VALUES(?,?,?,?,?,?)",
        (*key, r["previous"], json.dumps(prior)),
    )
    q(
        "UPDATE iq_months SET actor=?, body=? WHERE tenant=? AND plan=? AND month=? AND measure=?",
        (
            actor,
            json.dumps(dict(report=report, packet=packet, previous=r["previous"])),
            *key,
        ),
    )
    return report


def bank_line(packet, key, events, t):
    pub = base64.b64decode(os.environ["IQ_BANK_KEY"], validate=True)
    require(
        all(
            pub != base64.b64decode(os.environ[k], validate=True)
            for k in ("IQ_SETTLEMENT_KEY", "IQ_STEWARD_KEY", "IQ_RECEIPT_KEY")
            if os.getenv(k)
        )
    )
    r = signed(packet, "IQ_BANK_KEY")
    require(
        set(r)
        == set(
            "kind tenant plan month event reference day net_cents fee_cents currency invoice".split()
        )
    )
    require(
        r["kind"] == "iq-bank-v1"
        and r["currency"] == "USD"
        and (r["tenant"], r["plan"], r["month"]) == key
    )
    require(re.fullmatch("[0-9a-f]{64}", r["reference"]) and r["event"] in events)
    entry = events[r["event"]]
    require(entry["kind"] in ("payment", "refund") and entry["invoice"] == r["invoice"])
    require(dt.date.fromisoformat(entry["day"]) <= dt.date.fromisoformat(r["day"]) <= t)
    gross = entry["amount_cents"] * (1 if entry["kind"] == "payment" else -1)
    require(
        type(r["fee_cents"]) == type(r["net_cents"]) == int
        and 0 <= r["fee_cents"] < abs(gross)
        and gross == r["net_cents"] + r["fee_cents"]
    )
    return r


def match(q, key, packet, actor, t, rebuild):
    row = q(
        "SELECT body FROM iq_invoices WHERE tenant=? AND plan=? AND month=? FOR UPDATE",
        key,
    ).fetchone()
    require(row)
    statement = rebuild(q, key, json.loads(row[0]), t)
    entries = payer_ledger.read(q, key)
    payer_ledger.summary(statement, entries)
    r = bank_line(packet, key, {v["event"]: v for v in entries}, t)
    require(r["invoice"] == digest(statement))
    q(
        "INSERT INTO iq_bank VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
        (
            *key,
            r["event"],
            r["reference"],
            json.dumps(dict(packet=packet, actor=actor)),
        ),
    )
    saved = q(
        "SELECT body FROM iq_bank WHERE tenant=? AND plan=? AND month=? AND event=?",
        (*key, r["event"]),
    ).fetchone()
    require(
        saved
        and digest(signed(json.loads(saved[0])["packet"], "IQ_BANK_KEY")) == digest(r)
    )
    return balances(q, key, entries, t)


def balances(q, key, entries, t):
    cash = {v["event"]: v for v in entries if v["kind"] != "credit"}
    rows = q(
        "SELECT event,reference,body FROM iq_bank WHERE tenant=? AND plan=? AND month=?",
        key,
    ).fetchall()
    net = fees = 0
    for event, reference, body in rows:
        r = bank_line(json.loads(body)["packet"], key, cash, t)
        require(r["event"] == event and r["reference"] == reference)
        net += r["net_cents"]
        fees += r["fee_cents"]
    return dict(
        matched=len(rows),
        unmatched=len(cash) - len(rows),
        net_cents=net,
        fees_cents=fees,
    )
