"""Offline configuration checks. Values are never printed."""

import os, json, shutil


def inspect(env, plans):
    errors = []
    for k in [
        "DATABASE_URL",
        "PUBLIC_URL",
        "OIDC_ISSUER",
        "OIDC_SECRET",
        "COOKIE_KEY",
        "STRIPE_KEY",
        "STRIPE_WEBHOOK",
        "TOKEN_ENCRYPTION_KEYS",
        "TOKEN_ENCRYPTION_ACTIVE",
        "AUDIT_SIGNING_KEY",
        "METRICS_TOKEN",
    ] + ["PRICE_" + x.upper() for x in plans]:
        if not env.get(k):
            errors.append(k + " missing")
    for k in ("PUBLIC_URL", "OIDC_ISSUER"):
        if not env.get(k, "").startswith("https://"):
            errors.append(k + " needs HTTPS")
    if len(env.get("COOKIE_KEY", "")) < 32:
        errors.append("COOKIE_KEY too short")
    if not env.get("DATABASE_URL", "").startswith(("postgresql://", "postgres://")):
        errors.append("Postgres URL required")
    else:
        from urllib.parse import parse_qs, urlsplit
        options = parse_qs(urlsplit(env["DATABASE_URL"]).query)
        if options.get("sslmode") != ["verify-full"]:
            errors.append("Postgres requires sslmode=verify-full")
    if env.get("STORAGE_MODE") != "normalized":
        errors.append("Normalized claim storage required")
    try:
        import token_crypto
        token_crypto.keys(env)
    except ValueError as exc:
        errors.append(str(exc))
    if len(env.get("AUDIT_SIGNING_KEY", "")) < 32:
        errors.append("AUDIT_SIGNING_KEY too short")
    if len(env.get("METRICS_TOKEN", "")) < 32:
        errors.append("METRICS_TOKEN too short")
    if env.get("BILLING_MODE", "test") not in ("live", "test"):
        errors.append("Invalid billing mode")
    if env.get("BILLING_MODE") == "live" and env.get("ENABLE_LIVE_BILLING") != "yes":
        errors.append("Live billing is locked")
    if env.get("OPS_WEBHOOK") and not env.get("OPS_SIGNING_KEY"):
        errors.append("Notification signing key missing")
    if env.get("MODEL_URL") and not env.get("MODEL_NAME"):
        errors.append("MODEL_NAME missing")
    if env.get("FHIR_URL") and (
        not env.get("FHIR_TOKEN")
        or not env.get("FHIR_TENANT")
        or not env["FHIR_URL"].startswith("https://")
    ):
        errors.append("FHIR tenant, credential and HTTPS required")
    if len(set(env.get("PRICE_" + x.upper()) for x in plans)) != len(plans):
        errors.append("Each tier needs a distinct price")
    if env.get("SCHEDULER") == "temporal" and not env.get("TEMPORAL"):
        errors.append("TEMPORAL missing")
    if env.get("OUTBOX_MODE") == "dedicated" and not any(
        env.get(k)
        for k in (
            "TB_ADDRESSES",
            "REDIS_URL",
            "OPENSEARCH",
            "KAFKA",
            "DAPR_PORT",
            "FLUVIO",
        )
    ):
        errors.append("Dedicated outbox requires at least one destination")
    if env.get("TB_ADDRESSES"):
        for key, upper in (("TB_CLUSTER_ID", 2**128 - 1), ("TB_LEDGER", 2**32)):
            try:
                if not 0 < int(env.get(key, "")) < upper:
                    raise ValueError()
            except ValueError:
                errors.append(key + " requires a positive identifier")
    if env.get("FLUVIO") and not shutil.which("fluvio"):
        errors.append("Fluvio CLI not installed")
    if env.get("OPENSEARCH") and not env["OPENSEARCH"].startswith("https://"):
        errors.append("OpenSearch needs HTTPS")
    if env.get("REDIS_URL") and not env["REDIS_URL"].startswith("rediss://"):
        errors.append("Redis needs TLS")
    if env.get("KAFKA_CONSUMER") == "1" and not env.get("KAFKA"):
        errors.append("Consumer requires KAFKA")
    if env.get("KAFKA") and (
        not env.get("DAPR_PORT") or env.get("KAFKA_CONSUMER") == "1"
    ):
        try:
            opts = json.loads(env.get("KAFKA_OPTIONS") or "{}")
            if not isinstance(opts, dict) or opts.get(
                "security.protocol", ""
            ).upper() not in ("SSL", "SASL_SSL"):
                errors.append("Kafka needs TLS")
        except (ValueError, AttributeError):
            errors.append("Invalid Kafka options")
    if env.get("PAYER_ENABLED") == "yes" and not (
        env.get("PAYER_TOKEN")
        and env.get("PAYER_TENANT")
        and env.get("PAYER_URL", "").startswith("https://")
    ):
        errors.append("Payer requires HTTPS, approved tenant and token")
    if env.get("TB_WORKER") not in (None, "", "external", "local"):
        errors.append("Invalid ledger worker choice")
    return errors


if __name__ == "__main__":
    from billing import PLANS

    errors = inspect(os.environ, PLANS)
    if errors:
        raise SystemExit("\n".join(errors))
    print("Basic configuration present. External acceptance testing still required.")
