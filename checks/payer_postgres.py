"""Run only against a disposable local PostgreSQL cluster using PGPORT and PGPASSWORD."""

import tempfile, base64, datetime as dt, json, os, secrets, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import jwt, psycopg, subprocess, payer_audit
from cryptography.hazmat.primitives.asymmetric import rsa
import payer_iq, payer_protocol, payer_study, payer_origin
from cms_v28 import digest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def run(dsn):
    issuer = "https://identity.example.invalid"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    authority = Ed25519PrivateKey.generate()
    steward = Ed25519PrivateKey.generate()
    bank = Ed25519PrivateKey.generate()
    settlement = Ed25519PrivateKey.generate()
    cfg = dict(
        IQ_BANK_KEY=base64.b64encode(bank.public_key().public_bytes_raw()).decode(),
        IQ_SETTLEMENT_KEY=base64.b64encode(
            settlement.public_key().public_bytes_raw()
        ).decode(),
        IQ_MFA_ACR="2",
        IQ_STEWARD_KEY=base64.b64encode(
            steward.public_key().public_bytes_raw()
        ).decode(),
        DATABASE_URL=dsn,
        MODE="deployed",
        OIDC_ISSUER=issuer,
        IQ_TENANT="pilot",
        PUBLIC_URL="https://iq.example.invalid",
        IQ_CONTRACT_END="2099-01-01",
        IMAGE="iq@sha256:" + "a" * 64,
        MEDOPS_IQ_AUTHORITY=base64.b64encode(
            authority.public_key().public_bytes_raw()
        ).decode(),
        COOKIE_KEY=secrets.token_hex(32),
        OIDC_SECRET=secrets.token_hex(32),
    )
    with patch.dict(os.environ, cfg), patch.object(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        return_value=SimpleNamespace(key=key.public_key()),
    ):
        app = payer_iq.create_app()

        def call(
            role,
            p=None,
            tenant="pilot",
            aud="medops-iq",
            actor=None,
            acr="2",
            path="/studies",
        ):
            token = jwt.encode(
                dict(
                    iss=issuer,
                    acr=acr,
                    iat=int(time.time()),
                    exp=int(time.time()) + 120,
                    aud=aud,
                    sub=actor or role,
                    tenant=tenant,
                    resource_access={"medops-iq": dict(roles=[role])},
                ),
                key,
                algorithm="RS256",
            )
            c = app.test_client()
            return c.open(
                path,
                method="POST" if p else "GET",
                json=p,
                headers={"Authorization": "Bearer " + token, "X-Demo-Role": "director"},
            )

        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, IQ_HARDENED="1", IQ_ACCESS_POLICY=root + "/policy.json"
        ):
            path = Path(root) / "policy.json"
            day = dt.datetime.now(dt.timezone.utc).date()
            assert (
                call("sponsor").status_code == 403
                and call("sponsor", path="/ready").status_code == 503
            )
            who = payer_origin.principal("pilot", "sponsor")
            policy = dict(
                tenant="pilot",
                issued=str(day),
                expires=str(day + dt.timedelta(days=2)),
                blocked=[who],
                valid_after={},
            )
            path.write_text(json.dumps(policy))
            assert (
                call("sponsor").status_code == 403
                and call("reader1").status_code == 200
            )
            path.write_text(
                json.dumps(
                    dict(policy, blocked=[], valid_after={who: int(time.time()) + 60})
                )
            )
            assert call("sponsor", path="/mobile/iq").status_code == 403
            path.write_text(json.dumps(dict(policy, blocked=[])))
            assert call("sponsor").status_code == 200
            path.write_text(json.dumps(dict(policy, blocked=[], expires=str(day))))
            assert call("sponsor").status_code == 403
        assert call("sponsor", tenant="elsewhere").status_code == 403
        assert call("sponsor", aud="medops-global").status_code == 401
        assert call("admin").status_code == 403
        cohort = json.loads(Path("web/review-examples.json").read_text())["plan_load"]
        args = dict(
            action="open",
            product="Quality",
            target="DEMO-Q",
            protocol="demo",
            cohort=cohort,
        )
        assert call("sponsor", args).status_code == 422
        today = dt.datetime.now(dt.timezone.utc).date()
        assert call("sponsor", acr="1").status_code == 403
        raw = json.dumps(
            dict(
                kind="iq-source-v1",
                tenant="pilot",
                cohort=digest(cohort),
                source="training",
                permitted_use="validation",
                classification="synthetic",
                issued=str(today),
                expires=str(today + dt.timedelta(days=14)),
            )
        ).encode()
        args.update(
            roster={k: k for k in payer_origin.ROLES},
            provenance=dict(
                payload=base64.b64encode(raw).decode(),
                signature=base64.b64encode(steward.sign(raw)).decode(),
            ),
        )
        scope = payer_study.freeze(args, "sponsor", today, "pilot", False)["scope"]
        raw = json.dumps(
            payer_protocol.manifest(scope, today, today + dt.timedelta(days=10))
        ).encode()
        packet = dict(
            payload=base64.b64encode(raw).decode(),
            signature=base64.b64encode(authority.sign(raw)).decode(),
        )
        assert (
            call(
                "sponsor", dict(args, protocol="changed", authorization=packet)
            ).status_code
            == 422
        )
        s = call(
            "sponsor",
            dict(
                action="open",
                authorization=packet,
                roster=args["roster"],
                provenance=args["provenance"],
                product="Quality",
                target="DEMO-Q",
                protocol="demo",
                cohort=cohort,
            ),
        ).json
        assert call("director", actor="sponsor").status_code == 403
        assert (
            call(
                "director", dict(action="approve", ticket="p", id=s["id"], revision=1)
            ).status_code
            == 200
        )

        assert call("reader1").json["studies"][0]["queue"]
        assert not call("reader1", actor="intruder").json["studies"]
        assert (
            call(
                "reader1",
                actor="intruder",
                p=dict(
                    action="read",
                    id=s["id"],
                    revision=2,
                    label="Gap",
                    member="M1",
                    ticket="fixture",
                ),
            ).status_code
            == 403
        )
        import payer_portfolio

        def sign(key, value):
            raw = json.dumps(value).encode()
            return dict(
                payload=base64.b64encode(raw).decode(),
                signature=base64.b64encode(key.sign(raw)).decode(),
            )

        report = dict(payer_portfolio.training("pilot"), classification="retrospective")

        def portfolio(role, body):
            token = jwt.encode(
                dict(
                    iss=issuer,
                    sub=role,
                    acr="2",
                    iat=int(time.time()),
                    exp=int(time.time()) + 120,
                    aud="medops-iq",
                    tenant="pilot",
                    resource_access={"medops-iq": dict(roles=[role])},
                ),
                key,
                algorithm="RS256",
            )
            return app.test_client().open(
                "/portfolio",
                method="POST" if body else "GET",
                json=body,
                headers={"Authorization": "Bearer " + token},
            )

        post = dict(action="import", packet=sign(steward, report))
        assert portfolio("reader1", post).status_code == 403
        assert portfolio("sponsor", post).status_code == 200
        assert portfolio("sponsor", post).status_code == 409
        revised = dict(
            report,
            input=digest("amended feed"),
            totals=dict(
                report["totals"], paid_cents=report["totals"]["paid_cents"] - 1
            ),
        )
        correction = dict(
            kind="iq-correction-v1",
            previous=digest(report),
            reason=digest("late payment"),
            issued=str(today),
            report=revised,
        )
        update = dict(
            action="correct",
            plan="Example",
            month="2025-12",
            measure="DEMO-Q",
            packet=sign(steward, correction),
        )
        assert portfolio("compliance", update).status_code == 403
        assert portfolio("sponsor", update).json == revised
        assert portfolio("sponsor", update).status_code == 422
        assert portfolio("sponsor", None).json["months"][0]["corrected"]
        contract = dict(
            kind="iq-pmpm-v1",
            tenant="pilot",
            plan="Example",
            currency="USD",
            start="2025-01-01",
            end="2026-01-01",
            unit_cents=90,
        )
        bill = dict(
            action="approve",
            fingerprint=digest(revised),
            plan="Example",
            month="2025-12",
            measure="DEMO-Q",
            contract=sign(authority, contract),
        )
        assert portfolio("sponsor", bill).status_code == 403
        assert (
            portfolio("compliance", dict(bill, fingerprint=digest(report))).status_code
            == 409
        )
        statement = portfolio("compliance", bill).json
        assert statement["total_cents"] == 180000

        def settle(seq, cents, kind="payment", original=None, role="sponsor"):
            event = dict(
                type="iq-posting-v1",
                kind=kind,
                tenant="pilot",
                plan="Example",
                month="2025-12",
                currency="USD",
                event=digest(["payment", seq]),
                seq=seq,
                day=statement["issued"],
                amount_cents=cents,
                invoice=digest(statement),
                original=original,
            )
            return portfolio(
                role,
                dict(
                    action="post",
                    plan="Example",
                    month="2025-12",
                    packet=sign(settlement, event),
                ),
            )

        assert settle(1, 100, role="compliance").status_code == 403
        assert settle(1, 180001).status_code == 422
        assert settle(1, 10000).json["balance_cents"] == 170000
        assert settle(1, 10000).json["sequence"] == 1
        assert settle(1, 9000).status_code == 422 and settle(3, 9000).status_code == 422
        original = digest(["payment", 1])
        assert settle(2, 10001, "refund", original).status_code == 422
        assert settle(2, 5000, "refund", original).json["balance_cents"] == 175000
        assert settle(3, 5000, "credit").json["balance_cents"] == 170000
        assert settle(4, 170000).json["state"] == "Settled"
        assert statement["source"] == digest(revised)
        assert (
            portfolio(
                "sponsor",
                dict(
                    update,
                    packet=sign(
                        steward,
                        dict(
                            correction,
                            previous=digest(revised),
                            report=dict(revised, input=digest("late")),
                        ),
                    ),
                ),
            ).status_code
            == 422
        )

        def deposit(n, net, fee=0, ref=None, role="compliance", signer=bank):
            line = dict(
                kind="iq-bank-v1",
                tenant="pilot",
                plan="Example",
                month="2025-12",
                invoice=digest(statement),
                event=digest(["payment", n]),
                reference=digest(["bank", ref or n]),
                day=str(today),
                currency="USD",
                net_cents=net,
                fee_cents=fee,
            )
            return portfolio(
                role,
                dict(
                    action="bank",
                    plan="Example",
                    month="2025-12",
                    packet=sign(signer, line),
                ),
            )

        assert deposit(1, 10000, role="sponsor").status_code == 403
        assert deposit(1, 10000, signer=settlement).status_code == 422
        assert deposit(1, 9999).status_code == 422
        assert deposit(1, 9900, 100).json["unmatched"] == 2
        assert deposit(1, 9900, 100).json["matched"] == 1
        assert deposit(2, -5000, ref=1).status_code == 422
        assert deposit(2, -5000).status_code == 200
        assert deposit(3, 5000).status_code == 422
        assert deposit(4, 170000).json == dict(
            matched=3, unmatched=0, net_cents=174900, fees_cents=100
        )
        print("PASS access policy, signed correction and independent cash matching")
        assert portfolio("compliance", bill).status_code == 409

        assert (
            portfolio("sponsor", None).json["months"][0]["ledger"]["balance_cents"] == 0
        )
        with psycopg.connect(dsn) as conn:
            original = conn.execute("SELECT body FROM iq_invoices").fetchone()[0]
            changed = json.loads(original)
            changed["statement"]["unit_cents"] += 1
            conn.execute("UPDATE iq_invoices SET body=%s", (json.dumps(changed),))
        assert portfolio("sponsor", None).status_code == 422
        with psycopg.connect(dsn) as conn:
            conn.execute("UPDATE iq_invoices SET body=%s", (original,))
        if os.environ.get("IQ_LOCAL_LOAD") == "1":

            def sample(i):
                start = time.monotonic()
                resp = call("reader1")
                assert (
                    resp.status_code == 200
                    and len(resp.json["studies"][0]["queue"]) == 12
                )
                return 1000 * (time.monotonic() - start)

            for workers in (1, 16, 32):
                with ThreadPoolExecutor(workers) as pool:
                    latencies = sorted(pool.map(sample, range(256)))
                print(
                    "local signed study GET",
                    workers,
                    "workers 256 requests p95 ms",
                    round(latencies[243], 2),
                    flush=True,
                )

        def submit(role):
            return call(
                role,
                dict(
                    action="read",
                    id=s["id"],
                    revision=2,
                    label="Gap",
                    member="M1",
                    ticket="fixture",
                ),
            ).status_code

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(submit, ["reader1", "reader2"])) == [200, 409]
        with psycopg.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM iq_trail").fetchone() == (3,)
        rev = 3
        for role in ("reader1", "reader2"):
            for member in call(role).json["studies"][0]["queue"]:
                result = call(
                    role,
                    dict(
                        action="read",
                        member=member,
                        id=s["id"],
                        revision=rev,
                        label="Gap",
                        ticket="fixture",
                    ),
                )
                assert result.status_code == 200
                rev += 1
        issue = dict(operation="issue", revision=rev, id=s["id"])
        doc = call("director", issue, path="/reports")
        assert doc.status_code == 200
        verify = dict(issue, operation="verify", document=doc.json)
        assert call("director", verify, path="/reports").json["valid"]
        assert (
            call(
                "director", dict(action="stop", revision=rev, id=s["id"], ticket="stop")
            ).status_code
            == 200
        )
        assert call("director", verify, path="/reports").status_code == 403
        assert call("director", issue, path="/reports").status_code == 403
        # Generated identities and cohorts simulate the retrospective path only in this disposable database.
        from test_payer_iq import cohort as fake_cohort

        baselines = {}

        def panel(prefix):
            members = fake_cohort()
            for person in members["members"]:
                person["key"] = prefix + person["key"]
            baseline = {m["key"]: m["measures"]["DEMO-Q"] for m in members["members"]}
            baseline[prefix + "M0"] = "Met"
            baselines[prefix] = baseline
            roster = {
                role: (role if role in ("compliance", "sponsor") else prefix + role)
                for role in payer_origin.ROLES
            }
            end = today + dt.timedelta(days=7)
            source = sign(
                steward,
                dict(
                    kind="iq-source-v1",
                    cohort=digest(members),
                    baseline=digest(baseline),
                    tenant="pilot",
                    source=prefix,
                    classification="retrospective",
                    permitted_use="validation",
                    issued=str(today),
                    expires=str(end),
                ),
            )
            state = None

            def apply(role, action, **fields):
                nonlocal state
                state = payer_study.change(
                    state,
                    dict(action=action, **fields),
                    roster[role],
                    role,
                    today,
                    "pilot",
                    False,
                )

            apply(
                "sponsor",
                "open",
                cohort=members,
                protocol="validation",
                product="Quality",
                target="DEMO-Q",
                roster=roster,
                provenance=source,
            )
            state["authorization"] = sign(
                authority, payer_protocol.manifest(state["scope"], today, end)
            )
            state["provenance"] = source
            sid = state["id"]
            for stage in (
                "protocol",
                "permitted_use",
                "licensing",
                "security",
                "recovery",
            ):
                packet = sign(
                    authority,
                    dict(
                        kind="iq-program-v1",
                        tenant="pilot",
                        study=sid,
                        image=cfg["IMAGE"],
                        stage=stage,
                        artifact=digest([prefix, stage]),
                        sequence=1,
                        issued=str(today),
                        expires=str(end),
                        result="verified",
                    ),
                )
                apply("compliance", "milestone", packet=packet)
            apply("director", "approve", ticket="pilot")
            for role in ("reader1", "reader2"):
                for member, label in state["values"].items():
                    apply(role, "read", member=member, label=label, ticket="fixture")
            apply("director", "accept", ticket="accepted")
            rev = len(state["audit"])
            with psycopg.connect(dsn) as conn:
                conn.execute(
                    "INSERT INTO iq_studies VALUES(%s,%s,%s,%s)",
                    ("pilot", sid, rev, json.dumps(state)),
                )
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO iq_roster VALUES(%s,%s,%s,%s)",
                        [
                            ("pilot", principal, role, sid)
                            for role, principal in state["scope"]["roster"].items()
                        ],
                    )
                    cur.executemany(
                        "INSERT INTO iq_trail VALUES(%s,%s,%s,%s)",
                        [
                            ("pilot", sid, i, json.dumps(ev))
                            for i, ev in enumerate(state["audit"], 1)
                        ],
                    )
            return sid, rev

        first, v = panel("first")
        second, v2 = panel("second")
        measurement = dict(
            kind="iq-pilot-v1",
            tenant="pilot",
            study=second,
            day=str(today),
            baseline=baselines["second"],
            baseline_seconds=7200,
            iq_seconds=3600,
            hourly_cents=6000,
            pilot_fee_cents=7000,
        )
        pilot = dict(id=second, revision=v2, packet=sign(steward, measurement))
        result = call("sponsor", pilot, path="/pilot")
        assert (
            result.json["corrected"] == 1
            and result.json["estimated_net_cents"] == -1000
        )
        assert "secondM" not in result.get_data(as_text=True)
        assert call("reader1", pilot, path="/pilot").status_code == 403
        assert (
            call(
                "sponsor",
                dict(
                    pilot,
                    packet=sign(
                        steward, dict(measurement, baseline=baselines["first"])
                    ),
                ),
                path="/pilot",
            ).status_code
            == 403
        )
        body = dict(id=first, replica=second, revision=v)
        assert call("sponsor", body, path="/replication").status_code == 403
        comparison = call("compliance", body, path="/replication")
        assert (
            comparison.status_code == 200 and not comparison.json["production_approved"]
        )
        assert all(
            x["cases"] == 300 and x["pending"] for x in comparison.json["cohorts"]
        )
        assert (
            call(
                "director",
                dict(action="stop", revision=v2, id=second, ticket="stop"),
                actor="seconddirector",
            ).status_code
            == 200
        )
        assert call("compliance", body, path="/replication").status_code == 403
        assert call("sponsor", pilot, path="/pilot").status_code == 403
        print("PASS frozen baseline, cost analysis and withdrawal")
        print("PASS independent synthetic panel comparison and stop")
        print(
            "PASS signed settlement, complete study, report verification and revocation"
        )
        print(
            "PASS PostgreSQL, signed JWT, claim isolation, role pinning, concurrent revision and audit integrity"
        )


if __name__ == "__main__":
    settings = dict(
        host="127.0.0.1",
        port=int(os.environ["PGPORT"]),
        user="fixture",
        password=os.environ["PGPASSWORD"],
    )
    name = "iq_" + uuid.uuid4().hex
    with psycopg.connect(**settings, dbname="postgres", autocommit=True) as db:
        db.execute(
            psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name))
        )
        try:
            dsn = psycopg.conninfo.make_conninfo(**settings, dbname=name)
            run(dsn)
            before = payer_audit.snapshot(dsn)
            env = dict(os.environ, PGHOST="127.0.0.1", PGUSER="fixture")
            dump = subprocess.check_output(
                ["pg_dump", "-Fc", "--exclude-table-data=logins", name], env=env
            )
            restored = name + "_restore"
            db.execute(
                psycopg.sql.SQL("CREATE DATABASE {}").format(
                    psycopg.sql.Identifier(restored)
                )
            )
            try:
                start = time.monotonic()
                subprocess.run(
                    ["pg_restore", "--exit-on-error", "-d", restored],
                    env=env,
                    input=dump,
                    check=True,
                )
                after = payer_audit.snapshot(
                    psycopg.conninfo.make_conninfo(**settings, dbname=restored)
                )
                assert after == before
                print(
                    "PASS disposable payer restore",
                    len(after),
                    "tables",
                    round(time.monotonic() - start, 3),
                    "seconds",
                )
            finally:
                db.execute(
                    psycopg.sql.SQL("DROP DATABASE {}").format(
                        psycopg.sql.Identifier(restored)
                    )
                )
        finally:
            db.execute(
                psycopg.sql.SQL("DROP DATABASE {}").format(psycopg.sql.Identifier(name))
            )
