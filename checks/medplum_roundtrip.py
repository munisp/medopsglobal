"""Run against two disposable loopback-only Medplum instances with empty test databases."""

import os, json, uuid
from medplum_client import Client
from medplum_bridge import Bridge, address


def server(port):
    origin = f"http://127.0.0.1:{port}"
    return Client(
        origin + "/fhir/R4",
        origin + "/oauth2/token",
        os.environ["MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_ID"],
        os.environ["MEDPLUM_DEFAULT_SUPER_ADMIN_CLIENT_SECRET"],
        local=True,
    )


def seed(source):
    def create(kind, **v):
        return source.call("POST", kind, dict(resourceType=kind, **v))

    patient = create("Patient", active=True, name=[dict(family="Fixture")])
    subject = dict(reference=address(patient))
    org = create("Organization", name="Example Plan")
    payer = dict(reference=address(org), display="Example Plan")
    cov = create("Coverage", status="active", beneficiary=subject, payor=[payer])
    obs = create(
        "Observation",
        status="final",
        code=dict(text="Synthetic marker"),
        subject=subject,
        valueString="One",
    )
    eob = create(
        "ExplanationOfBenefit",
        status="active",
        type=dict(text="professional"),
        use="claim",
        patient=subject,
        created="2026-01-01",
        insurer=payer,
        provider=payer,
        outcome="complete",
        insurance=[dict(focal=True, coverage=dict(reference=address(cov)))],
    )
    return patient, cov, obs, eob


def run():
    source, target = server(18501), server(18502)
    patient, cov, obs, eob = seed(source)
    namespace = str(uuid.uuid4())
    bridge = Bridge(source, target, namespace, target.project())
    selection = [
        dict(type=v["resourceType"], id=v["id"]) for v in (patient, cov, obs, eob)
    ]
    import payer_exchange

    request = dict(
        tenant="fixture",
        project=source.project(),
        study=namespace,
        member="M1",
        patient=patient["id"],
        provider=eob["provider"]["reference"].split("/")[1],
        purpose="documentation",
    )
    first = payer_exchange.exchange(source, request)
    assert (
        first["status"] == "requested"
        and payer_exchange.exchange(source, request) == first
    )
    original = source.read("Task", first["task"])
    source.call("PUT", address(original), dict(original, status="completed"))
    assert (
        payer_exchange.exchange(source, request, first["task"])["status"] == "completed"
    )
    print("PASS IQ provider request, conditional replay and completion")
    initial, _ = bridge.sync(selection)
    assert initial["writes"] == 4
    again, _ = bridge.sync(selection)
    assert again["writes"] == 0
    source.call("PUT", address(obs), dict(obs, valueString="Two"))
    changed, _ = bridge.sync(selection)
    assert changed["writes"] == 1
    dest = target.read(*changed["versions"][address(obs)]["target"].split("/"))
    assert dest["valueString"] == "Two"
    assert (
        dest["subject"]["reference"] == initial["versions"][address(patient)]["target"]
    )
    transfer = dict(
        patient=patient["id"],
        eob=eob["id"],
        id=namespace,
        purpose="documentation",
        versions=initial["versions"],
    )
    opened = bridge.outbound(transfer)
    assert opened["status"] == "requested"
    assert bridge.outbound(transfer)["task"] == opened["task"]
    task = source.read("Task", opened["task"])
    source.call("PUT", address(task), dict(task, status="completed"))
    done = bridge.outbound(transfer, task["id"])
    assert done["status"] == "completed"
    assert (
        target.read(*done["snapshot"]["versions"][address(task)]["target"].split("/"))[
            "status"
        ]
        == "completed"
    )
    source.call("PUT", address(eob), dict(eob, disposition="Revised"))
    try:
        bridge.outbound(dict(transfer, id="unapproved-change"))
        raise AssertionError("Stale EOB released")
    except ValueError:
        assert (
            source.lookup("Task", bridge.identity("outbound/unapproved-change")) is None
        )
    print(
        json.dumps(
            dict(
                stale_blocked=True,
                initial=initial["writes"],
                unchanged=again["writes"],
                changed=changed["writes"],
                task_status=done["status"],
                synthetic=True,
            )
        )
    )


def workflow():
    import main, medplum_sync as sync, datetime as dt
    from flask import Flask

    tenant = "fixture-" + uuid.uuid4().hex
    source, target = server(18501), server(18502)
    patient, cov, obs, eob = seed(source)
    end = str(sync.today() + dt.timedelta(days=10))
    cfg = dict(
        tenant=tenant,
        route="fixture",
        expires=end,
        writeback=True,
        types=["Patient", "Coverage", "ExplanationOfBenefit", "Observation", "Task"],
    )
    bridge = Bridge(source, target, tenant, target.project())
    app = Flask("fixture")
    actor = ["operator"]
    sync.install(
        app,
        main.db,
        lambda: (tenant, actor[0], ["admin", "interop_" + actor[0]]),
        main.products_for,
        True,
        lambda: cfg,
    )
    c = app.test_client()

    def post(**p):
        r = c.post("/interoperability", json=p)
        assert r.status_code == 200, r.status_code
        return r.json

    def latest():
        return c.get("/interoperability").json["jobs"][0]

    def drive():
        assert sync.once(main.db, main.change, main.products_for, cfg, bridge)
        return latest()

    job = post(
        action="request",
        patient=patient["id"],
        eob=eob["id"],
        expires=end,
        consent="Synthetic",
        purpose="documentation",
        amount="21.50",
        owner="Demo",
        due=end,
        reason="Documentation",
        additional=[
            dict(type="Coverage", id=cov["id"]),
            dict(type="Observation", id=obs["id"]),
        ],
    )
    actor[0] = "reviewer"
    post(action="approve", id=job["id"], rev=job["rev"])
    imported = drive()
    assert imported["phase"] == "Imported", imported["phase"]
    post(action="send", id=job["id"], rev=imported["rev"])
    waiting = drive()
    assert waiting["phase"] == "Waiting"
    task = source.read("Task", waiting["task"])
    source.call("PUT", address(task), dict(task, status="completed"))
    post(action="refresh", id=job["id"], rev=waiting["rev"])
    closed = drive()
    assert closed["phase"] == "Completed"
    space, _ = main.change(tenant, "fixture")
    rows = [r for r in space["items"] if r["id"] == closed["claim"]]
    assert (
        len(rows) == 1
        and rows[0]["interop"]["status"] == "completed"
        and rows[0]["paid"] == 0
        and rows[0]["amount"] == 2150
    )
    print(
        json.dumps(
            dict(
                claim_count=len(rows),
                task=closed["status"],
                state=rows[0]["state"],
                financial_writes=0,
                synthetic=True,
            )
        )
    )


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["DB"] = tmp + "/fixture.db"
        for name in ("DATABASE_URL", "OIDC_ISSUER", "MODE", "MEDOPS_INTEROP_CONFIG"):
            os.environ.pop(name, None)
        run()
        if os.environ.get("MEDPLUM_TEST_DB_PASSWORD"):
            import psycopg

            database = "fixture_" + uuid.uuid4().hex
            settings = dict(
                host="127.0.0.1",
                port=15471,
                user="fixture",
                password=os.environ["MEDPLUM_TEST_DB_PASSWORD"],
            )
            with psycopg.connect(dbname="postgres", autocommit=True, **settings) as pg:
                pg.execute(
                    psycopg.sql.SQL("CREATE DATABASE {}").format(
                        psycopg.sql.Identifier(database)
                    )
                )
                try:
                    os.environ["DATABASE_URL"] = psycopg.conninfo.make_conninfo(
                        dbname=database, **settings
                    )
                    workflow()
                    print("PASS PostgreSQL exchange journal")
                finally:
                    pg.execute(
                        psycopg.sql.SQL("DROP DATABASE {}").format(
                            psycopg.sql.Identifier(database)
                        )
                    )
        else:
            workflow()
