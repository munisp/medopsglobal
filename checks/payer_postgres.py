"""Run only against a disposable local PostgreSQL cluster using PGPORT and PGPASSWORD."""

import base64, datetime as dt, json, os, secrets, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import jwt, psycopg
from cryptography.hazmat.primitives.asymmetric import rsa
import payer_iq, payer_protocol, payer_study
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def run(dsn):
    issuer = "https://identity.example.invalid"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    authority = Ed25519PrivateKey.generate()
    cfg = dict(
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

        def call(role, p=None, tenant="pilot", aud="medops-iq", actor=None):
            token = jwt.encode(
                dict(
                    iss=issuer,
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
                "/studies",
                method="POST" if p else "GET",
                json=p,
                headers={"Authorization": "Bearer " + token, "X-Demo-Role": "director"},
            )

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
            run(psycopg.conninfo.make_conninfo(**settings, dbname=name))
        finally:
            db.execute(
                psycopg.sql.SQL("DROP DATABASE {}").format(psycopg.sql.Identifier(name))
            )
