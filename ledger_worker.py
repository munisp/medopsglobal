"""Dedicated worker on a supported ledger host. No web, FHIR or payer credentials."""

from contextlib import contextmanager
import os, time, logging, sys
import integrations


@contextmanager
def db():
    import psycopg

    with psycopg.connect(os.environ["LEDGER_DATABASE_URL"], connect_timeout=5) as c:
        yield lambda sql, args=(): c.execute(sql.replace("?", "%s"), args)


def cycle(database, sink):
    n = integrations.deliver(database, True, "tigerbeetle", sink, limit=3)
    integrations.beat(database, "tigerbeetle")
    import healthcheck
    healthcheck.beat("ledger")
    return n


if __name__ == "__main__":
    if not all(
        os.getenv(k)
        for k in ["TB_ADDRESSES", "TB_CLUSTER_ID", "TB_LEDGER", "LEDGER_DATABASE_URL"]
    ):
        raise SystemExit("Missing dedicated ledger configuration")
    if sys.argv[1:] == ["verify"]:
        n = integrations.reconcile(db, os.environ["AUTOMATION_TENANT"])
        if not n:
            raise SystemExit("No journal entries")
        print("Verified entries", n)
    elif sys.argv[1:] == ["serve"]:
        sink = integrations.Sinks()
        while True:
            try:
                if cycle(db, sink):
                    continue
            except Exception as e:
                logging.error("Ledger worker failed %s", type(e).__name__)
            time.sleep(3)
    else:
        raise SystemExit("Choose verify or serve")
