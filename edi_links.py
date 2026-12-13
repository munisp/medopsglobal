"""Match acknowledgments, keep exceptions visible, never infer settlement."""

import json, os, hashlib, hmac, re
from decimal import Decimal
from x12 import check, parse


def init(q):
    q(
        """CREATE TABLE IF NOT EXISTS edi_refs(tenant TEXT,scope TEXT,ref TEXT,uid TEXT,side TEXT,
       PRIMARY KEY(tenant,scope,ref,uid,side))"""
    )
    q(
        """CREATE TABLE IF NOT EXISTS edi_bank(tenant TEXT,scope TEXT,trace TEXT,deposit TEXT,uid TEXT,actor TEXT,
       PRIMARY KEY(tenant,scope,trace), UNIQUE(tenant,deposit), UNIQUE(tenant,uid))"""
    )


def digest(*values):
    return hmac.new(
        os.environ["EDI_FILE_KEY"].encode(), json.dumps(values).encode(), hashlib.sha256
    ).hexdigest()


def scope():
    return digest(
        *(
            os.getenv("EDI_" + x)
            for x in ("SENDER", "RECEIVER", "PAYER", "PROVIDER", "USAGE", "PARTNERSHIP")
        )
    )


def index(q, t, uid, raw, outbound):
    isa, tx, _ = parse(raw)
    kind, rows = tx[0]
    refs = set()
    if outbound:
        gs = raw.split(raw[105])[1].strip().split(raw[3])
        refs.add(digest("group", gs[1], gs[6]))
        refs.add(digest("set", gs[1], gs[6], rows[0][1], rows[0][2]))
    if kind == "999":
        group = next(r for r in rows if r[0] == "AK1")
        sets = [r for r in rows if r[0] == "AK2"]
        if not sets:
            refs.add(digest("group", group[1], group[2]))
        for r in sets:
            refs.add(digest("set", group[1], group[2], r[1], r[2]))
    patient_level = False
    for r in rows:
        if r[0] == "HL":
            patient_level = r[3] in ("PT", "22", "23")
        if (kind.startswith("837") and r[0] == "CLM") or (
            kind == "835" and r[0] == "CLP"
        ):
            refs.add(digest("claim", r[1]))
        if r[0] == "TRN" and len(r) > 2 and r[2]:
            family = {
                "277CA": "claim",
                "270": "elig",
                "271": "elig",
                "276": "status",
                "277": "status",
            }.get(kind)
            if family and (kind != "277CA" or (r[1] == "2" and patient_level)):
                refs.add(digest(family, r[2]))
    for ref in refs:
        q(
            "INSERT INTO edi_refs VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
            (t, scope(), ref, uid, "out" if outbound else "in"),
        )


def links(q, t, uid):
    rows = q(
        """SELECT a.ref,b.uid FROM edi_refs a LEFT JOIN
      (SELECT r.* FROM edi_refs r JOIN edi_files f ON f.tenant=r.tenant AND f.id=r.uid
       WHERE r.side='out' AND f.state IN ('sending','receipt','response','uncertain','review','confirmed')) b
      ON a.tenant=b.tenant AND a.scope=b.scope AND a.ref=b.ref
      WHERE a.tenant=? AND a.uid=? AND a.side='in'""",
        (t, uid),
    ).fetchall()
    refs = {}
    for ref, match in rows:
        ids = refs.setdefault(ref, set())
        if match:
            ids.add(match)
    return dict(
        matched=sorted({next(iter(v)) for v in refs.values() if len(v) == 1}),
        ambiguous=sum(len(v) > 1 for v in refs.values()),
        unmatched=sum(not v for v in refs.values()),
    )


def cents(value):
    check(
        re.fullmatch(r"-?(?:[0-9]{1,12}(?:\.[0-9]{1,2})?|\.[0-9]{1,2})", value),
        "Invalid monetary value",
    )
    return int(Decimal(value) * 100)


def statement(raw):
    _, tx, comp = parse(raw)
    check(len(tx) == 1 and tx[0][0] == "835")
    rows = tx[0][1]

    def one(tag):
        found = [r for r in rows if r[0] == tag]
        check(len(found) == 1)
        return found[0]

    bpr, trn = one("BPR"), one("TRN")
    check(trn[2].strip() and trn[3].strip() and bpr[3] in ("C", "D"))
    total = cents(bpr[2]) * (1 if bpr[3] == "C" else -1)
    claims = 0
    offsets = 0
    adjustments = []
    exceptions = []
    current = None

    def finish():
        if current and current["charge"] != current["paid"] + current["cas"]:
            exceptions.append("claim imbalance")

    for r in rows:
        if r[0] == "CLP":
            finish()
            current = dict(charge=cents(r[3]), paid=cents(r[4]), cas=0)
            claims += current["paid"]
            if r[2] not in ("1", "2", "3") or current["paid"] <= 0:
                exceptions.append("denial, reversal or other status")
        elif r[0] == "CAS":
            check(current is not None)
            for i in range(2, len(r), 3):
                if not r[i]:
                    continue
                value = cents(r[i + 1])
                current["cas"] += value
                adjustments.append([r[1], r[i], value])
        elif r[0] == "PLB":
            check(len(r) >= 5 and (len(r) - 3) % 2 == 0)
            for i in range(3, len(r), 2):
                value = cents(r[i + 1])
                offsets += value
                adjustments.append(["PLB", r[i].split(comp)[0], value])
        elif r[0] == "CUR":
            exceptions.append("currency review")
    finish()
    if claims - offsets != total:
        exceptions.append("payment imbalance")
    if bpr[4] != "ACH" or total <= 0:
        exceptions.append("non-credit ACH")
    return dict(
        payment=total,
        claims=claims,
        provider_adjustments=offsets,
        adjustments=adjustments,
        exceptions=sorted(set(exceptions)),
    ), digest(trn[2], trn[3])


def match_bank(q, t, uid, actor, raw, data):
    result, trace = statement(raw)
    check(not result["exceptions"], "Review payment exceptions")
    check(
        data["amount"] == str(result["payment"])
        and trace == digest(data["trace"], data["origin"]),
        "Deposit amount or trace mismatch",
    )
    check(re.fullmatch("[A-Za-z0-9._-]{4,100}", data["deposit"]))
    check(
        q(
            "INSERT INTO edi_bank VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            (t, scope(), trace, digest(data["deposit"]), uid, actor),
        ).rowcount,
        "Duplicate deposit or remittance",
    )
    return result
