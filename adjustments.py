"""Reconcile provider-reported principal movements. No money movement API calls."""

import time, uuid
from flask import request, abort
from common import text, require
import integrations

KINDS = {
    "refund.created": "refund",
    "refund.updated": "refund",
    "refund.failed": "refund_return",
    "charge.dispute.funds_withdrawn": "dispute",
    "charge.dispute.funds_reinstated": "restored",
}
EVENTS = set(KINDS) | {"invoice_payment.paid"}


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS payment_links(intent TEXT PRIMARY KEY,invoice TEXT NOT NULL)"
    )
    q("CREATE INDEX IF NOT EXISTS link_invoice ON payment_links(invoice)")
    q(
        """CREATE TABLE IF NOT EXISTS adjustments(
        id TEXT PRIMARY KEY,event TEXT UNIQUE,intent TEXT,provider_ref TEXT,kind TEXT,cents BIGINT,stamp BIGINT,
        proposer TEXT,ticket TEXT,reviewer TEXT,posted BIGINT,UNIQUE(provider_ref,kind))"""
    )
    q("CREATE INDEX IF NOT EXISTS adjustment_intent ON adjustments(intent)")


def link(q, intent, invoice):
    require(
        isinstance(intent, str)
        and intent.startswith("pi_")
        and isinstance(invoice, str)
        and invoice
    )
    q("INSERT INTO payment_links VALUES(?,?) ON CONFLICT DO NOTHING", (intent, invoice))
    require(
        q("SELECT invoice FROM payment_links WHERE intent=?", (intent,)).fetchone()
        == (invoice,),
        "Conflicting invoice",
    )


def record(q, event):
    typ = event["type"]
    obj = event["data"]["object"]
    if typ == "invoice_payment.paid":
        if obj["payment"]["type"] != "payment_intent":
            return "ignored"
        require(obj["status"] == "paid" and obj["currency"] == "usd")
        link(q, obj["payment"]["payment_intent"], obj["invoice"])
        return "linked"
    kind = KINDS[typ]
    if kind == "refund" and obj.get("status") != "succeeded":
        return "ignored"
    intent = text(obj, "payment_intent")
    ref = text(obj, "id")
    amount = obj["amount"]
    require(
        obj["currency"] == "usd"
        and type(amount) is int
        and amount > 0
        and intent.startswith("pi_")
    )
    require(ref.startswith("re_" if kind.startswith("refund") else "dp_"))
    key = uuid.uuid5(
        uuid.NAMESPACE_URL, "medops-global/adjustment/" + kind + "/" + ref
    ).hex
    if q(
        "INSERT INTO adjustments VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL,NULL) ON CONFLICT DO NOTHING",
        (key, event["id"], intent, ref, kind, amount, event["created"]),
    ).rowcount:
        return "review"
    require(
        q("SELECT intent,cents FROM adjustments WHERE id=?", (key,)).fetchone()
        == (intent, amount)
    )
    return "duplicate"


JOIN = """ FROM adjustments a JOIN payment_links l ON a.intent=l.intent
 JOIN receipts r ON r.invoice=l.invoice AND r.kind='invoice.paid'
 JOIN contracts c ON c.ref=r.ref """


def report(q, tenant):
    return [
        dict(
            id=k,
            invoice=i,
            reference=ref,
            kind=kind,
            cents=n,
            proposer=p,
            ticket=ticket,
            reviewer=reviewer,
            posted=stamp,
        )
        for k, i, ref, kind, n, p, ticket, reviewer, stamp in q(
            "SELECT a.id,l.invoice,a.provider_ref,a.kind,a.cents,a.proposer,a.ticket,a.reviewer,a.posted"
            + JOIN
            + "WHERE c.tenant=? ORDER BY (a.posted IS NULL) DESC,a.stamp DESC LIMIT 500",
            (tenant,),
        ).fetchall()
    ]


def review(q, tenant, actor, p, lock):
    key = text(p, "id")
    row = q(
        "SELECT a.provider_ref,a.kind,a.cents,a.proposer,a.reviewer,l.invoice,r.cents"
        + JOIN
        + "WHERE a.id=? AND c.tenant=?"
        + lock,
        (key, tenant),
    ).fetchone()
    require(row, "Unknown adjustment")
    ref, kind, n, proposer, reviewer, invoice, total = row
    require(not reviewer)
    if p.get("op") == "propose":
        require(
            not proposer
            and q(
                "UPDATE adjustments SET proposer=?,ticket=? WHERE id=? AND proposer IS NULL",
                (actor, text(p, "ticket"), key),
            ).rowcount
            == 1
        )
        return
    require(
        p.get("op") == "approve"
        and proposer
        and actor != proposer
        and p.get("confirmed") is True,
        "Independent approval required",
    )
    # The receipt lock serializes concurrent approvals against the same invoice.
    prior = q(
        "SELECT a.provider_ref,a.kind,a.cents"
        + JOIN
        + "WHERE l.invoice=? AND c.tenant=? AND a.posted IS NOT NULL",
        (invoice, tenant),
    ).fetchall()
    reverse = {"restored": "dispute", "refund_return": "refund"}
    if kind in reverse:
        require((ref, reverse[kind], n) in prior, "Match original debit first")
    net = sum(-v if k in reverse else v for _, k, v in prior)
    require(
        0 <= net + (-n if kind in reverse else n) <= total,
        "Reconcile principal with original invoice",
    )
    sides = [
        "Subscriptions" if kind.startswith("refund") else "DisputeClearing",
        "Processor",
    ]
    if kind in reverse:
        sides.reverse()
    require(
        q(
            "UPDATE adjustments SET reviewer=?,posted=? WHERE id=? AND reviewer IS NULL",
            (actor, int(time.time()), key),
        ).rowcount
        == 1
    )
    q("INSERT INTO journals VALUES(?,?,?,?,?)", (key, tenant, *sides, n))
    integrations.stage(q, tenant, key, 0, True)


def install(app, db, identity, dsn):
    @app.post("/finance/adjustments")
    def handle_adjustment():
        tenant, actor, roles = identity()
        if "admin" not in roles:
            abort(403)
        p = request.get_json()
        if not isinstance(p, dict):
            abort(400)
        try:
            with db() as q:
                review(q, tenant, actor, p, " FOR UPDATE OF r,a" if dsn else "")
        except (ValueError, KeyError, TypeError):
            abort(409)
        return dict(ok=True)
