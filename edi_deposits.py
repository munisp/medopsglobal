"""Match signed deposit batches in either arrival order without posting cash."""

import base64, json, os, re, time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from edi_links import digest, scope, statement
from x12 import check


def init(q):
    q(
        """CREATE TABLE IF NOT EXISTS edi_match_lock(tenant TEXT PRIMARY KEY,rev BIGINT)"""
    )
    q(
        """CREATE TABLE IF NOT EXISTS edi_credits(tenant TEXT,scope TEXT,deposit TEXT,trace TEXT,
       cents BIGINT,proof TEXT,state TEXT,PRIMARY KEY(tenant,deposit))"""
    )
    q("""CREATE TABLE IF NOT EXISTS edi_eras(tenant TEXT,scope TEXT,uid TEXT,trace TEXT,
       cents BIGINT,state TEXT,PRIMARY KEY(tenant,uid))""")
    for table in ("edi_credits", "edi_eras"):
        q(f"CREATE INDEX IF NOT EXISTS {table}_trace ON {table}(tenant,scope,trace)")


def lock(q, t):
    q(
        "INSERT INTO edi_match_lock VALUES(?,1) ON CONFLICT(tenant) DO UPDATE SET rev=edi_match_lock.rev+1",
        (t,),
    )


def resolve(q, t, trace):
    s = scope()
    rows = q(
        "SELECT deposit,cents,state FROM edi_credits WHERE tenant=? AND scope=? AND trace=?",
        (t, s, trace),
    ).fetchall()
    eras = q(
        "SELECT uid,cents,state FROM edi_eras WHERE tenant=? AND scope=? AND trace=?",
        (t, s, trace),
    ).fetchall()
    if not rows or not eras:
        return
    if (
        len(rows) == len(eras) == 1
        and rows[0][1] == eras[0][1]
        and eras[0][2] == "waiting"
        and rows[0][2] == "waiting"
    ):
        uid = eras[0][0]
        if q(
            "INSERT INTO edi_bank VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            (t, s, trace, rows[0][0], uid, "signed-bank"),
        ).rowcount:
            q("UPDATE edi_eras SET state='matched' WHERE tenant=? AND uid=?", (t, uid))
            q(
                "UPDATE edi_credits SET state='matched' WHERE tenant=? AND deposit=?",
                (t, rows[0][0]),
            )
            q(
                "INSERT INTO edi_log VALUES(?,?,?,?,?)",
                (t, uid, "signed-bank", "deposit_matched", int(time.time())),
            )
            return
    if len(rows) == len(eras) == 1 and rows[0][2] == eras[0][2] == "matched":
        return
    for table in ("edi_credits", "edi_eras"):
        q(
            f"UPDATE {table} SET state='review' WHERE tenant=? AND scope=? AND trace=?",
            (t, s, trace),
        )


def register(q, t, uid, raw):
    if not os.getenv("EDI_BANK_PUBLIC"):
        return
    try:
        report, trace = statement(raw)
    except (ValueError, IndexError):
        report, trace = {"exceptions": ["invalid"], "payment": 0}, digest(
            "invalid", uid
        )
    lock(q, t)
    q(
        "INSERT INTO edi_eras VALUES(?,?,?,?,?,?)",
        (
            t,
            scope(),
            uid,
            trace,
            report["payment"],
            "review" if report["exceptions"] else "waiting",
        ),
    )
    resolve(q, t, trace)


def ingest(q, t, p):
    try:
        payload = base64.b64decode(p["payload"], validate=True)
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(os.environ["EDI_BANK_PUBLIC"], validate=True)
        )
        key.verify(base64.b64decode(p["signature"], validate=True), payload)
        data = json.loads(payload)
        check(
            data["tenant"] == t
            and data["payer"] == os.environ["EDI_PAYER"]
            and data["usage"] == os.environ.get("EDI_USAGE", "T")
            and data["receiver"] == os.environ["EDI_SENDER"]
            and data["currency"] == "USD"
            and data["status"] == "settled"
        )
        credits = data["credits"]
        check(isinstance(credits, list) and 0 < len(credits) <= 500)
    except Exception:
        raise ValueError("Bank signature or scope invalid") from None
    proof = digest("bank", p["payload"])
    lock(q, t)
    traces = set()
    inserted = 0
    for c in credits:
        check(
            re.fullmatch("[A-Za-z0-9._-]{4,100}", c["deposit"])
            and type(c["cents"]) == int
            and 0 < c["cents"] < 10**14
        )
        check(
            all(
                isinstance(c[k], str) and 0 < len(c[k].strip()) <= 100
                for k in ("origin", "trace")
            )
        )
        deposit = digest(c["deposit"])
        trace = digest(c["trace"], c["origin"])
        row = (t, scope(), deposit, trace, c["cents"], proof, "waiting")
        if q(
            "INSERT INTO edi_credits VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING", row
        ).rowcount:
            inserted += 1
        else:
            check(
                q(
                    "SELECT scope,trace,cents FROM edi_credits WHERE tenant=? AND deposit=?",
                    (t, deposit),
                ).fetchone()
                == (scope(), trace, c["cents"]),
                "Conflicting bank reference",
            )
        traces.add(trace)
    for trace in sorted(traces):
        resolve(q, t, trace)
    return proof, inserted
