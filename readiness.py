"""Read-only MedOps staging checks."""

import os, sys, json
from preflight import inspect
from billing import PLANS
import stream, integrations


def assess(env, status=None, observations=None):
    failures = inspect(env, PLANS)
    if env.get("MODE") != "deployed":
        failures.append("Deployment mode required")
    if env.get("SCHEDULER") != "temporal" or env.get("TEMPORAL_TLS") != "1":
        failures.append("Configure Temporal with TLS")
    if env.get("OUTBOX_MODE") != "dedicated":
        failures.append("Dedicated publisher required for full profile")
    if env.get("KAFKA_CONSUMER") != "1":
        failures.append("Consumer not enabled")
    for k in (
        "AUTOMATION_TENANT",
        "REDIS_URL",
        "FHIR_TOKEN",
        "FHIR_URL",
        "FHIR_TENANT",
        "OPENSEARCH",
        "DAPR_PORT",
        "KAFKA",
    ):
        if not env.get(k):
            failures.append(k + " missing for full profile")
    if env.get("BILLING_MODE", "test") != "test" or not env.get(
        "STRIPE_KEY", ""
    ).startswith("sk_test_"):
        failures.append("Use test merchant for staging")
    if not status or not observations:
        failures.append("No runtime observation")
    else:
        failures.extend(status["warnings"])
        for name in status["enabled"]:
            if not any(
                x["destination"] == name and x["state"] == "sent"
                for x in status["delivery"]
            ):
                failures.append(name + " has no confirmed delivery")
        if any(x["state"] != "sent" for x in status["delivery"]):
            failures.append("Delivery backlog remains")
        if observations["rev"] <= 0 or len(set(observations.values())) != 1:
            failures.append(
                "Database, Redis and Kafka revisions differ or no synthetic activity"
            )
    return dict(
        decision="BLOCKED" if failures else "STAGING CHECK PASSED",
        issues=failures,
        observations=observations,
    )


def observe():
    import psycopg

    t = os.environ["AUTOMATION_TENANT"]
    revision = stream.cache_revision(t)
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as c:
        c.read_only = True

        def q(sql, params=()):
            return c.execute(sql.replace("?", "%s"), params)

        status = integrations.status(q, t)
        rev = q("SELECT rev FROM spaces WHERE tenant=?", (t,)).fetchone()[0]
        latest = max((x["latest"] for x in stream.activity(q, t)), default=0)
    return status, dict(rev=rev, redis=revision, kafka=latest)


if __name__ == "__main__":
    inputs = ()
    if "--runtime" in sys.argv:
        try:
            inputs = observe()
        except Exception:
            print("Runtime observation unavailable", file=sys.stderr)
    result = assess(os.environ, *inputs)
    print(json.dumps(result, indent=2))
    sys.exit(2 if result["issues"] else 0)
