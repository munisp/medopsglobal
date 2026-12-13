"""Hosted recurring billing. No card numbers or clinical data enter checkout metadata."""

import os, json, time, uuid, datetime as dt
import requests, stripe
from flask import request, abort
import domain as d
import adjustments

CARE = d.slug == "carebridge-africa"
PLANS = {
    "carebridge-africa": d.fees if CARE else {},
    "govwiniq": {"Starter": 19900, "Professional": 49900, "Enterprise": 199900},
    "medops-global": {"Practice": 1000000, "Group": 2500000, "Enterprise": 5000000},
}[d.slug]


# New subscriptions only in dedicated deployments. Preserve legacy price IDs by default.
if d.slug == "medops-global" and os.getenv("MEDOPS_PRICING") == "hybrid":
    PLANS = {
        "Starter": 49900,
        "Professional": 150000,
        "Growth": 500000,
        "Enterprise": 1500000,
    }


def init(q):
    adjustments.init(q)
    q(
        "CREATE TABLE IF NOT EXISTS contracts (ref TEXT PRIMARY KEY, tenant TEXT NOT NULL, subject TEXT NOT NULL, plan TEXT NOT NULL, customer TEXT, subscription TEXT UNIQUE, status TEXT NOT NULL, until_at BIGINT DEFAULT 0, updated BIGINT DEFAULT 0, url TEXT, UNIQUE(tenant,subject))"
    )
    q(
        "CREATE TABLE IF NOT EXISTS receipts (event TEXT PRIMARY KEY, ref TEXT, invoice TEXT UNIQUE, kind TEXT, cents BIGINT, created BIGINT)"
    )


def price(plan):
    return os.environ["PRICE_" + plan.upper()]


def remote(path, params, key):
    response = requests.post(
        "https://api.stripe.com/v1/" + path,
        auth=(os.environ["STRIPE_KEY"], ""),
        headers={"Idempotency-Key": key, "Stripe-Version": "2025-06-30.basil"},
        data=params,
        timeout=12,
        allow_redirects=False,
    )
    response.raise_for_status()
    return response.json()


def valid(q, tenant, subject="org"):
    return bool(
        q(
            "SELECT 1 FROM contracts WHERE tenant=? AND subject=? AND until_at>? AND status IN ('paid','past_due')",
            (tenant, subject, int(time.time())),
        ).fetchone()
    )


def account(q, tenant):
    return [
        dict(subject=a, plan=b, status=c, until=u, portal=bool(customer))
        for a, b, c, u, customer in q(
            "SELECT subject,plan,status,until_at,customer FROM contracts WHERE tenant=?",
            (tenant,),
        ).fetchall()
    ]


def reserve(q, tenant, subject, plan, now):
    if plan not in PLANS or not bundle(plan):
        abort(400)
    if CARE:
        row = q("SELECT body FROM spaces WHERE tenant=?", (tenant,)).fetchone()
        if not row or not any(
            r["id"] == subject
            and r["state"] in ["Payment due", "Renewal due"]
            and r["plan"] == plan
            and r.get("consent")
            for r in json.loads(row[0])["items"]
        ):
            abort(409)
    ref = uuid.uuid4().hex
    q(
        "INSERT INTO contracts(ref,tenant,subject,plan,status,updated) VALUES(?,?,?,?,'pending',?) ON CONFLICT(tenant,subject) DO NOTHING",
        (ref, tenant, subject, plan, now),
    )
    old, p, status, stamp, url = q(
        "SELECT ref,plan,status,updated,url FROM contracts WHERE tenant=? AND subject=?",
        (tenant, subject),
    ).fetchone()
    if status == "expired":
        if (
            q(
                "UPDATE contracts SET ref=?,plan=?,status='pending',updated=?,url=NULL WHERE ref=? AND status='expired'",
                (ref, plan, now, old),
            ).rowcount
            != 1
        ):
            abort(409)
        return ref, None
    if status != "pending" or p != plan:
        abort(409)
    return old, url


def consume(q, e, lock):
    kind = e["type"]
    o = e["data"]["object"]
    created = e["created"]
    if kind in adjustments.EVENTS:
        return adjustments.record(q, e)
    if kind not in (
        "invoice.paid",
        "invoice.payment_failed",
        "customer.subscription.deleted",
        "checkout.session.completed",
        "checkout.session.expired",
    ):
        return "ignored"
    details = (
        (o.get("parent") or {}).get("subscription_details")
        or o.get("subscription_details")
        or {}
    )
    ref = (details.get("metadata") or o.get("metadata") or {}).get("order")
    if not ref:
        return "ignored"
    row = q(
        "SELECT tenant,subject,plan,customer,subscription,status,until_at,updated FROM contracts WHERE ref=?"
        + lock,
        (ref,),
    ).fetchone()
    if not row:
        return "ignored"
    tenant, subject, plan, cust, sub, status, until, stamp = row
    if q("SELECT 1 FROM receipts WHERE event=?", (e["id"],)).fetchone():
        return "duplicate"
    sid = (
        details.get("subscription")
        or o.get("subscription")
        or (o["id"] if kind == "customer.subscription.deleted" else None)
    )
    customer = o.get("customer")
    if kind != "checkout.session.expired" and (
        not sid or not customer or (sub and sid != sub) or (cust and customer != cust)
    ):
        raise ValueError("Contract mismatch")
    inv = None
    amount = 0
    if kind == "invoice.paid":
        inv = o["id"]
        if o.get("payment_intent"):
            adjustments.link(q, o["payment_intent"], inv)
        if q("SELECT 1 FROM receipts WHERE invoice=?", (inv,)).fetchone():
            return "duplicate"
        amount = o["amount_paid"]
        items = o["lines"]["data"]
        if (
            len(items) != 1
            or o["currency"] != "usd"
            or amount != PLANS[plan]
            or o.get("paid_out_of_band")
        ):
            raise ValueError("Review invoice amount")
        item = items[0]
        actual = ((item.get("pricing") or {}).get("price_details") or {}).get(
            "price"
        ) or (item.get("price") or {}).get("id")
        if actual != price(plan):
            raise ValueError("Review price")
        end = item["period"]["end"]
        if end > until and status != "cancelled":
            until = end
            status = "paid"
    elif (
        kind == "invoice.payment_failed" and created >= stamp and status != "cancelled"
    ):
        status = "past_due"
    elif kind == "customer.subscription.deleted":
        status = "cancelled"
    elif kind == "checkout.session.expired" and status == "pending" and not sub:
        status = "expired"
    elif kind == "checkout.session.completed" and status == "pending":
        status = "awaiting payment"
    if inv:
        import integrations

        journal = uuid.uuid5(uuid.NAMESPACE_URL, d.slug + "/stripe/" + inv).hex
        q(
            "INSERT INTO journals VALUES(?,?,?,?,?)",
            (journal, tenant, "Processor", "Subscriptions", amount),
        )
        integrations.stage(q, tenant, journal, 0, True)
    q(
        "INSERT INTO receipts VALUES(?,?,?,?,?,?)",
        (e["id"], ref, inv, kind, amount, created),
    )
    q(
        "UPDATE contracts SET customer=?,subscription=?,status=?,until_at=?,updated=?,url=NULL WHERE ref=?",
        (customer or cust, sid or sub, status, until, max(created, stamp), ref),
    )
    return "recorded"


def reconcile(q, s, tenant, today):
    if not CARE:
        return False
    changed = False
    for subject, status, end, ref in q(
        "SELECT subject,status,until_at,ref FROM contracts WHERE tenant=?", (tenant,)
    ).fetchall():
        r = next((x for x in s["items"] if x["id"] == subject), None)
        if not r or r["state"] == "Cancelled":
            continue
        if status == "cancelled":
            d.apply(
                s, "cancel", dict(id=subject, reason="Processor cancellation"), today
            )
            changed = True
        elif (
            status in ("paid", "past_due")
            and end > time.time()
            and r.get("consent")
            and end > r.get("processor_end", 0)
        ):
            key = ref + "-" + str(end)
            if r["state"] == "Active":
                r["state"] = "Renewal due"
            if r["state"] in ["Payment due", "Renewal due"]:
                d.apply(s, "settle", dict(id=subject, ref=key), today)
                r.update(
                    processor_end=end,
                    renew=str(dt.datetime.fromtimestamp(end, dt.timezone.utc).date()),
                )
                changed = True
    return changed


def install(app, db, identity, dsn):
    adjustments.install(app, db, identity, dsn)

    @app.route("/billing", methods=["GET", "POST"])
    def billing():
        tenant, actor, roles = identity()
        if "admin" not in roles and "billing" not in roles:
            abort(403)
        if request.method == "GET":
            with db() as q:
                return dict(
                    plans=PLANS,
                    products={k: bundle(k) for k in PLANS},
                    contracts=account(q, tenant),
                    enabled=bool(os.getenv("STRIPE_KEY")),
                    care=CARE,
                )
        if not request.is_json or not os.getenv("STRIPE_KEY"):
            abort(409)
        p = request.json
        subject = p.get("subject") if CARE else "org"
        origin = os.environ["PUBLIC_URL"].rstrip("/")
        try:
            if p.get("portal"):
                with db() as q:
                    row = q(
                        "SELECT customer FROM contracts WHERE tenant=? AND subject=?",
                        (tenant, subject),
                    ).fetchone()
                if not row or not row[0]:
                    abort(409)
                return dict(
                    url=remote(
                        "billing_portal/sessions",
                        dict(customer=row[0], return_url=origin),
                        uuid.uuid4().hex,
                    )["url"]
                )
            plan = p["plan"]
            with db() as q:
                ref, url = reserve(q, tenant, subject, plan, int(time.time()))
            if url:
                return dict(url=url)
            res = remote(
                "checkout/sessions",
                {
                    "mode": "subscription",
                    "success_url": origin + "/?checkout=returned",
                    "cancel_url": origin + "/",
                    "line_items[0][price]": price(plan),
                    "line_items[0][quantity]": 1,
                    "metadata[order]": ref,
                    "subscription_data[metadata][order]": ref,
                },
                ref,
            )
            with db() as q:
                q(
                    "UPDATE contracts SET url=? WHERE ref=? AND status='pending'",
                    (res["url"], ref),
                )
            return dict(url=res["url"])
        except (requests.RequestException, KeyError):
            return {"error": "Billing service or price unavailable"}, 503

    @app.post("/events/stripe")
    def stripe_event():
        if not os.getenv("STRIPE_WEBHOOK"):
            abort(503)
        raw = request.get_data()
        try:
            stripe.Webhook.construct_event(
                raw,
                request.headers.get("Stripe-Signature", ""),
                os.environ["STRIPE_WEBHOOK"],
            )
            event = json.loads(raw)
            if event["livemode"] != (os.getenv("BILLING_MODE", "test") == "live"):
                abort(400)
            with db() as q:
                result = consume(q, event, " FOR UPDATE" if dsn else "")
            return {"result": result}
        except (ValueError, TypeError, KeyError, stripe.SignatureVerificationError):
            abort(400)


# Preserve legacy subscriptions unless a deployment explicitly configures a bundle.
PRODUCTS = ("Revenue", "Integrity", "Risk", "Quality")


def bundle(plan):
    if plan not in PLANS:
        return []
    enabled = set(
        os.getenv("MEDOPS_PRODUCTS_" + plan.upper(), ",".join(PRODUCTS)).split(",")
    )
    if (
        not enabled <= set(PRODUCTS)
        or "Revenue" not in enabled
        or (
            ("Risk" in enabled or "Quality" in enabled) and not set(PRODUCTS) <= enabled
        )
    ):
        return []
    return [x for x in PRODUCTS if x in enabled]


def products(q, tenant):
    row = q(
        "SELECT plan FROM contracts WHERE tenant=? AND subject='org' AND status IN ('paid','past_due') AND until_at>?",
        (tenant, int(time.time())),
    ).fetchone()
    return bundle(row[0]) if row else []
