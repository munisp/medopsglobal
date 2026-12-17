"""Read-only production checks for MedOps. Approval records remain under external change control."""

import argparse, datetime as dt, hashlib, json, os, re
from pathlib import Path
import requests
import billing, domain, payer, integrations, preflight, readiness

import edi_release, exchange, enrollment

GATES = (
    edi_release.GATES
    + "privacy clinical payer fhir coding remittance ai stripe keycloak tigerbeetle opensearch fluvio openappsec wazuh opencti kubecost flink spark ray sedona settlement capacity recovery security support audit migration observability".split()
)


def evidence(path, image, now):
    root = Path(path).resolve()
    d = json.loads((root / "acceptance.json").read_text())
    if (
        not re.fullmatch(r"[\w./:-]+@sha256:[0-9a-f]{64}", image)
        or d["image"] != image
        or not d["target"]
        or d["target"] != os.getenv("PUBLIC_URL")
    ):
        return ["Release identity mismatch"]
    issues = []
    for k in GATES:
        try:
            record = d["records"][k]
            file = root / (k + ".pdf")
            if (
                record["status"] != "accepted"
                or not record["owner"].strip()
                or not record["ticket"].strip()
                or (
                    k
                    in set(edi_release.GATES)
                    | {"security", "capacity", "support", "recovery"}
                    and (
                        not record["reviewer"].strip()
                        or record["reviewer"].strip().casefold()
                        == record["owner"].strip().casefold()
                    )
                )
                or not dt.date.fromisoformat(record["verified"])
                <= now
                < dt.date.fromisoformat(record["expires"])
                or file.is_symlink()
                or not 0 < file.stat().st_size <= 32 * 1024**2
                or hashlib.sha256(file.read_bytes()).hexdigest() != record["sha256"]
            ):
                raise ValueError()
        except (KeyError, TypeError, ValueError, AttributeError, OSError):
            issues.append(k + " acceptance missing, expired or mismatched")
    return issues


def machine_evidence(path, image, now=None):
    """Bind measured capacity/recovery reports to the reviewed acceptance manifest."""
    import time
    now = now or time.time()
    root = Path(path).resolve()
    acceptance = json.loads((root / "acceptance.json").read_text())
    issues = []
    for kind in ("capacity", "recovery"):
        try:
            file = root / (kind + ".json")
            if file.is_symlink() or not 0 < file.stat().st_size <= 5 * 1024**2:
                raise ValueError()
            raw = file.read_bytes()
            record = acceptance["records"][kind]
            if hashlib.sha256(raw).hexdigest() != record["report_sha256"]:
                raise ValueError()
            report = json.loads(raw)
            if report["target"] != os.environ["PUBLIC_URL"] or report["image"] != image or not 0 <= now - report["end"] < 31 * 86400:
                raise ValueError()
            if kind == "capacity":
                if not (
                    report["kind"] == "production-capacity" and type(report["users"]) is int
                    and report["users"] >= 5000 and report["tenants"] >= 3
                    and report["duration_seconds"] >= 300 and report["requests"] >= report["users"]
                    and report["errors"] == 0 and report["status"] == {"200": report["requests"]}
                    and 0 <= report["latency_seconds"]["p95"] <= 2
                ):
                    raise ValueError()
            else:
                if not (
                    report["kind"] == "production-recovery" and report["verified_restore"] is True
                    and report["financial_reconciled"] is True and report["duplicate_postings"] == 0
                    and report["multi_region"] is True and report["independent_reviewer"] is True
                    and 0 <= report["rpo_seconds"] <= 300 and 0 < report["rto_seconds"] <= 1800
                ):
                    raise ValueError()
        except (KeyError, TypeError, ValueError, OSError):
            issues.append(kind + " measured evidence missing, stale or mismatched")
    return issues


def get(url, **kwargs):
    r = requests.get(url, timeout=(4, 12), allow_redirects=False, **kwargs)
    if r.status_code != 200:
        raise ValueError()
    return r.json()


def prices():
    for plan, amount in billing.PLANS.items():
        key = billing.price(plan)
        if not re.fullmatch("price_[a-zA-Z0-9]+", key):
            raise ValueError()
        p = get(
            "https://api.stripe.com/v1/prices/" + key,
            auth=(os.environ["STRIPE_KEY"], ""),
        )
        r = p["recurring"]
        if not (
            p["id"] == key
            and p["active"] is True
            and p["livemode"] is True
            and p["currency"] == "usd"
            and p["unit_amount"] == amount
            and r["interval"] == "month"
            and r["interval_count"] == 1
            and r["usage_type"] == "licensed"
        ):
            raise ValueError()


def discovery():
    issuer = os.environ["OIDC_ISSUER"]
    d = get(issuer.rstrip("/") + "/.well-known/openid-configuration")
    if d["issuer"] != issuer or not all(
        d[k].startswith("https://")
        for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")
    ):
        raise ValueError()
    if not get(d["jwks_uri"])["keys"]:
        raise ValueError()


def runtime():
    s, r = readiness.observe()
    if (
        s["warnings"]
        or r["rev"] <= 0
        or len(set(r.values())) != 1
        or any(x["state"] != "sent" for x in s["delivery"])
        or set(s["enabled"]) != {x["destination"] for x in s["delivery"]}
    ):
        raise ValueError()


def mirror():
    import psycopg

    t = os.environ["AUTOMATION_TENANT"]
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as c:
        c.read_only = True
        raw = c.execute(
            "SELECT body FROM events WHERE tenant=%s ORDER BY rev DESC LIMIT 1", (t,)
        ).fetchone()[0]
        event = integrations.projection(t, raw)
        headers = (
            {"Authorization": os.environ["SEARCH_AUTH"]}
            if os.getenv("SEARCH_AUTH")
            else {}
        )
        if (
            get(
                os.environ["OPENSEARCH"].rstrip("/")
                + "/"
                + domain.slug
                + "/_doc/"
                + event["id"],
                headers=headers,
            )["_source"]
            != event
        ):
            raise ValueError()
        rows = c.execute(
            "SELECT tenant,id,debit,credit,cents FROM journals WHERE tenant=%s ORDER BY id",
            (t,),
        )
        batch = rows.fetchmany(50)
        if not batch:
            raise ValueError()
        while batch:
            integrations.tb_batch(batch, "verify")
            batch = rows.fetchmany(50)


def merchant():
    auth = (os.environ["STRIPE_KEY"], "")
    base = "https://api.stripe.com/v1/"
    account = get(base + "account", auth=auth)
    if account["charges_enabled"] is not True or account["payouts_enabled"] is not True:
        raise ValueError()
    target = os.environ["PUBLIC_URL"].rstrip("/") + "/events/stripe"
    events = {
        *billing.adjustments.EVENTS,
        "invoice.paid",
        "invoice.payment_failed",
        "customer.subscription.deleted",
        "checkout.session.completed",
        "checkout.session.expired",
    }
    params = {"limit": 100}
    for _ in range(10):
        page = get(base + "webhook_endpoints", auth=auth, params=params)
        for item in page["data"]:
            if (
                item["url"] == target
                and item["livemode"] is True
                and item["status"] == "enabled"
                and (
                    "*" in item["enabled_events"]
                    or events.issubset(item["enabled_events"])
                )
            ):
                return
        if not page["has_more"]:
            break
        params["starting_after"] = page["data"][-1]["id"]
    raise ValueError()


def paid_invoice():
    import psycopg, uuid

    tenant = os.environ["AUTOMATION_TENANT"]
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as c:
        c.read_only = True
        if c.execute(
            "SELECT 1 FROM adjustments WHERE posted IS NULL LIMIT 1"
        ).fetchone():
            raise ValueError()
        invoice, amount, customer, subscription = c.execute(
            """SELECT r.invoice,r.cents,c.customer,c.subscription FROM receipts r JOIN contracts c ON c.ref=r.ref
            WHERE c.tenant=%s AND r.kind='invoice.paid' AND c.status='paid' ORDER BY r.created DESC LIMIT 1""",
            (tenant,),
        ).fetchone()
        if not re.fullmatch("in_[A-Za-z0-9]+", invoice) or amount <= 0:
            raise ValueError()
        journal = uuid.uuid5(uuid.NAMESPACE_URL, "medops-global/stripe/" + invoice).hex
        if not c.execute(
            "SELECT 1 FROM journals WHERE tenant=%s AND id=%s AND debit='Processor' AND credit='Subscriptions' AND cents=%s",
            (tenant, journal, amount),
        ).fetchone():
            raise ValueError()
    p = get(
        "https://api.stripe.com/v1/invoices/" + invoice,
        auth=(os.environ["STRIPE_KEY"], ""),
    )
    sub = ((p.get("parent") or {}).get("subscription_details") or {}).get(
        "subscription"
    ) or p.get("subscription")
    if not (
        p["id"] == invoice
        and p["livemode"] is True
        and p["status"] == "paid"
        and not p.get("paid_out_of_band")
        and p["currency"] == "usd"
        and p["amount_paid"] == amount
        and customer
        and customer == p["customer"]
        and subscription
        and subscription == sub
    ):
        raise ValueError()


def partners():
    import specialist

    result = specialist.fetch({"source": os.environ["FHIR_CHECK_EOB"]})
    if result["status"] != "active":
        raise ValueError()
    import chart_intelligence

    chart = chart_intelligence.inline(
        os.environ["AUTOMATION_TENANT"],
        dict(ehr="Default", name=os.environ["FHIR_CHECK_EOB"]),
        dict(document=os.environ["FHIR_CHECK_DOCUMENT"]),
    )
    if not chart["body"].strip() or len(chart["body"]) > 180000:
        raise ValueError()
    health = get(
        os.environ["PAYER_URL"].rstrip("/") + "/health",
        headers={"Authorization": "Bearer " + os.environ["PAYER_TOKEN"]},
    )
    if health.get("ready") is not True or not {"eligibility", "appeal"}.issubset(
        health["capabilities"]
    ):
        raise ValueError()


def check(folder, online):
    e = os.environ
    errors = preflight.inspect(e, billing.PLANS)
    for k, v in dict(
        MODE="deployed",
        BILLING_MODE="live",
        ENABLE_LIVE_BILLING="yes",
        SCHEDULER="temporal",
        TEMPORAL_TLS="1",
        OUTBOX_MODE="dedicated",
        KAFKA_CONSUMER="1",
        STORAGE_MODE="normalized",
        MIGRATION_MODE="verify",
        READY_REQUIRE_HEARTBEATS="1",
        TRUST_PROXY="1",
    ).items():
        if e.get(k) != v:
            errors.append(k + " not configured for production")
    for k in [
        *integrations.FLAGS.values(),
        "AUTOMATION_TENANT",
        "FHIR_TENANT",
        "FHIR_URL",
        "FHIR_TOKEN",
        "FHIR_CHECK_EOB",
        "FHIR_CHECK_DOCUMENT",
        "PAYER_TENANT",
        "PAYER_URL",
        "PAYER_TOKEN",
    ]:
        if not e.get(k):
            errors.append(k + " missing")
    if not e.get("STRIPE_KEY", "").startswith("sk_live_"):
        errors.append("Live merchant key required")
    if not payer.configured(e.get("AUTOMATION_TENANT")) or e.get(
        "FHIR_TENANT"
    ) != e.get("AUTOMATION_TENANT"):
        errors.append("Validate FHIR and partner gateway with the designated tenant")
    try:
        edi_release.verify(exchange.route())
        import base64

        signed = json.loads(base64.b64decode(e["EDI_PERMIT"]))
        expected = edi_release.candidate(folder)
        if (
            any(
                signed[k] != expected[k]
                for k in ("owner", "reviewer", "evidence", "payer_matrix")
            )
            or signed["expires"] > expected["expires"]
        ):
            errors.append("Release evidence changed since signature")
        if e.get("EDI_ENABLED") != "1" or (
            e.get("EDI_PROVIDER") == "stedi" and e.get("EDI_POLL") != "1"
        ):
            errors.append("EDI delivery or mailbox disabled")
    except Exception:
        errors.append("EDI permit, enrollment or coding catalog invalid")
    try:
        import base64
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        Ed25519PublicKey.from_public_bytes(
            base64.b64decode(e["MEDOPS_SLO_AUTHORITY"], validate=True)
        )
        if e["MEDOPS_SLO_AUTHORITY"] == e["EDI_AUTHORITY"]:
            errors.append("Use independent monitoring and release keys")
    except Exception:
        errors.append("Monitoring authority missing or invalid")
    import launch

    now = dt.datetime.now(dt.timezone.utc).date()
    errors.extend(launch.check_iq(folder, now))
    try:
        errors.extend(
            evidence(
                folder, e.get("IMAGE", ""), dt.datetime.now(dt.timezone.utc).date()
            )
        )
        errors.extend(machine_evidence(folder, e.get("IMAGE", "")))
    except (KeyError, TypeError, ValueError, OSError):
        errors.append("Acceptance manifest unavailable")
    if e.get("MEDOPS_FULL_EXPERIENCE") == "enabled":
        import readiness_ai, analytics_acceptance

        errors.extend(analytics_acceptance.check(e.get("AUTOMATION_TENANT", ""), now))

        errors.extend(
            "Missing release evidence for " + gate
            for gate in readiness_ai.check(e.get("AUTOMATION_TENANT", ""), now)
        )
    if online and not errors:
        try:
            errors.extend(launch.installed(folder, now))
        except Exception:
            errors.append("IQ workspace approval verification failed")
    if online and not errors:
        for test in [
            prices,
            merchant,
            paid_invoice,
            discovery,
            runtime,
            mirror,
            partners,
            enrollment.check_route,
        ]:
            try:
                test()
            except Exception:
                errors.append(test.__name__ + " verification failed")
    else:
        errors.append("Live checks incomplete")
    return errors


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("folder")
    a.add_argument("--online", action="store_true")
    args = a.parse_args()
    errors = check(args.folder, args.online)
    print(
        json.dumps(
            dict(
                decision="BLOCKED" if errors else "READY FOR RELEASE REVIEW",
                issues=errors,
            ),
            indent=2,
        )
    )
    raise SystemExit(2 if errors else 0)
