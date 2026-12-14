import base64, datetime as dt, json, os, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import payer_program as program, payer_population as batch, payer_prepare, payer_portfolio, payer_exchange, payer_audit, payer_study
from payer_iq import create_app
from medplum_client import Client
from cms_v28 import digest


def key(k):
    return base64.b64encode(k.public_key().public_bytes_raw()).decode()


def sign(k, r):
    raw = json.dumps(r).encode()
    return dict(
        payload=base64.b64encode(raw).decode(),
        signature=base64.b64encode(k.sign(raw)).decode(),
    )


class Evidence(unittest.TestCase):
    def setUp(self):
        self.a = Ed25519PrivateKey.generate()
        self.b = Ed25519PrivateKey.generate()
        self.c = Ed25519PrivateKey.generate()
        env = patch.dict(
            os.environ,
            IMAGE="fixture",
            MEDOPS_IQ_AUTHORITY=key(self.a),
            IQ_STEWARD_KEY=key(self.b),
            IQ_RECEIPT_KEY=key(self.c),
        )
        env.start()
        self.addCleanup(env.stop)
        self.t = dt.date(2026, 12, 1)
        self.study = dict(
            id="s",
            scope=dict(synthetic=False, tenant="t", product="Quality"),
            phase="Accepted",
            accepted_on="2026-11-01",
        )

    def test_milestones_expire_and_withdraw(self):
        r = dict(
            kind="iq-program-v1",
            tenant="t",
            study="s",
            image="fixture",
            stage="licensing",
            sequence=1,
            issued="2026-11-01",
            expires="2027-01-01",
            artifact=digest("document"),
            result="verified",
        )

        def status(t):
            return next(
                v["result"]
                for v in program.status(self.study, t)
                if v["stage"] == "licensing"
            )

        with self.assertRaises(ValueError):
            program.record(self.study, sign(self.b, r), self.t)
        program.record(self.study, sign(self.a, r), self.t)
        self.assertEqual(status(self.t), "verified")
        self.assertEqual(status(dt.date(2027, 1, 1)), "expired or invalid")
        with self.assertRaises(ValueError):
            program.record(self.study, sign(self.a, r), self.t)
        program.record(
            self.study,
            sign(
                self.a,
                dict(r, sequence=2, result="withdrawn", artifact=digest("withdrawn")),
            ),
            self.t,
        )
        self.assertEqual(status(self.t), "withdrawn")
        self.assertFalse(program.guidance(self.study, self.t)["automatic_release"])

    def test_reconcile_external_only(self):
        def post(stage, result, file="1"):
            v = dict(
                kind="iq-external-receipt-v1",
                tenant="t",
                study="s",
                day=str(self.t),
                file=digest(file),
                evidence=digest(stage),
                stage=stage,
                result=result,
            )
            program.reconcile(self.study, sign(self.c, v), self.t)

        with self.assertRaises(ValueError):
            post("IDSS submission", "Accepted")
        post("Handoff", "Sent")
        with self.assertRaises(ValueError):
            post("IDSS import", "Accepted", "2")
        post("IDSS import", "Accepted")
        post("IDSS submission", "Accepted")
        self.assertEqual(program.guidance(self.study, self.t)["filing"], "Accepted")
        with self.assertRaises(ValueError):
            post("IDSS submission", "Accepted")

    def test_provider_task(self):
        r = dict(
            project="project",
            study="s",
            member="m",
            tenant="t",
            patient="a",
            provider="b",
            purpose="documentation",
        )
        stored = {}

        def fixture(method, url, **kwargs):
            path = url.split("/fhir/R4/")[-1]
            if url.endswith("/token"):
                return dict(access_token="fixture")
            if url.endswith("/auth/me"):
                return dict(project=dict(id="project"), membership=dict(admin=False))
            if path == "metadata":
                return dict(
                    resourceType="CapabilityStatement",
                    fhirVersion="4.0.1",
                    status="active",
                    rest=[
                        dict(
                            mode="server",
                            resource=[
                                dict(
                                    type="Task",
                                    interaction=[
                                        dict(code=k)
                                        for k in ["read", "create", "search-type"]
                                    ],
                                )
                            ],
                        )
                    ],
                )
            if path in ("Patient/a", "Organization/b"):
                kind, i = path.split("/")
                return dict(resourceType=kind, id=i, active=True)
            if path == "Task" and method == "GET":
                return dict(
                    resourceType="Bundle",
                    type="searchset",
                    entry=[dict(resource=v) for v in stored.values()],
                )
            if path == "Task" and method == "POST":
                self.assertIn("If-None-Exist", kwargs["headers"])
                self.assertFalse(stored)
                stored["1"] = dict(kwargs["json"], id="1", meta=dict(versionId="1"))
                return stored["1"]
            if path == "DocumentReference/d":
                return document
            self.assertEqual(path, "Task/1")
            return stored["1"]

        with patch("medplum_client.json_request", side_effect=fixture):
            c = Client(
                "https://med.example.invalid/fhir/R4",
                "https://med.example.invalid/token",
                "client",
                "fixture",
            )
            initial = payer_exchange.exchange(c, r)
            self.assertEqual(initial, payer_exchange.exchange(c, r))
            stored["1"]["status"] = "completed"
            self.assertEqual(payer_exchange.exchange(c, r, "1")["status"], "completed")
            document = dict(
                resourceType="DocumentReference",
                id="d",
                meta=dict(versionId="2"),
                subject=dict(reference="Patient/a"),
                custodian=dict(reference="Organization/b"),
                status="current",
                docStatus="final",
                content=[dict(attachment=dict(url="Binary/1"))],
            )
            ref = dict(reference="DocumentReference/d")
            stored["1"]["output"] = [dict(valueReference=ref)]
            authorized = dict(r, documents={"d": "2"})
            self.assertEqual(
                payer_exchange.exchange(c, authorized, "1")["documents"][0][
                    "fingerprint"
                ],
                digest(document),
            )
            with self.assertRaises(ValueError):
                payer_exchange.exchange(c, dict(r, documents={"d": "1"}), "1")
            document["subject"]["reference"] = "Patient/other"
            with self.assertRaises(ValueError):
                payer_exchange.exchange(c, authorized, "1")
            ref["reference"] = "https://example.invalid/DocumentReference/d"
            with self.assertRaises(ValueError):
                payer_exchange.exchange(c, authorized, "1")
            stored["1"]["for"]["reference"] = "Patient/other"
            with self.assertRaises(ValueError):
                payer_exchange.exchange(c, r, "1")

    def test_lab_and_statement_isolation(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, MODE="demo", OIDC_ISSUER=""
        ):
            c = create_app(demo_db=folder + "/db").test_client()
            self.assertEqual(
                c.get("/simulation", headers={"X-Demo-Role": "reader2"}).status_code,
                403,
            )
            self.assertEqual(
                c.post("/simulation", json=dict(size="Enterprise")).status_code, 422
            )
            self.assertEqual(
                c.post("/simulation", json=dict(cohort="private")).status_code, 422
            )
            self.assertEqual(
                c.post("/portfolio", json=dict(action="import")).status_code, 200
            )
            self.assertEqual(
                c.post(
                    "/portfolio",
                    json=dict(
                        action="approve",
                        plan="Example",
                        month="2025-12",
                        measure="DEMO-Q",
                    ),
                    headers={"X-Demo-Role": "compliance"},
                ).status_code,
                403,
            )

    def test_drift_and_audit(self):
        doc = json.loads(Path("web/review-examples.json").read_text())["rq_import"][
            "document"
        ]
        values = payer_prepare.prepare(doc)
        self.assertEqual(values["summary"]["measures"]["DEMO-Q"]["Gap"], 1)
        self.assertFalse(values["summary"]["clinical_use"])
        s = payer_study.change(
            None,
            dict(
                action="open",
                product="Quality",
                cohort=values["cohort"],
                target="DEMO-Q",
                protocol="fixture",
            ),
            "demo-sponsor",
            "sponsor",
            self.t,
            "training",
            True,
        )
        payer_audit.verify(s, s["audit"])
        s["phase"] = "Accepted"
        with self.assertRaises(ValueError):
            payer_audit.verify(s, s["audit"])

    @unittest.skipUnless(os.getenv("CMS_ARCHIVE"), "official archive required")
    def test_risk_variance(self):
        doc = json.loads(Path("web/review-examples.json").read_text())["rq_import"][
            "document"
        ]
        people = {
            m["key"]: dict(
                dob="1950-01-01",
                sex=1,
                orec=0,
                ltimcaid=0,
                nemcaid=0,
                segment="COMMUNITY_NA",
                diagnoses=["E119"],
            )
            for m in doc["plan"]["members"]
        }
        result = payer_prepare.prepare(
            doc, Path(os.environ["CMS_ARCHIVE"]).read_bytes(), people
        )
        self.assertEqual(result["summary"]["risk"]["members"], 2)
        self.assertEqual(len(result["variance"]), 2)

    def test_partitions_and_forecast(self):
        try:
            import pyarrow
        except ImportError:
            self.skipTest("Requires optional analytics dependencies")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "parts"
            m = batch.simulate(path, 1500)
            r = batch.aggregate(path, m)
            import payer_fleet

            with patch.dict(
                os.environ, IQ_BATCH_KEY=base64.b64encode(os.urandom(32)).decode()
            ):
                out = Path(tmp)
                with self.assertRaises(ValueError):
                    payer_fleet.run(path, out, m, 1)
                self.assertEqual(payer_fleet.run(path, out, m, 1, 0), r)
                piece = next(out.glob("*-0.json"))
                packet = json.loads(piece.read_bytes())
                packet["rows"][0][1][2]["paid_cents"] = 1
                piece.write_text(json.dumps(packet))
                with self.assertRaises(ValueError):
                    payer_fleet.run(path, out, m, 1)
            self.assertEqual(r["totals"]["members"], 1500)
            self.assertEqual(
                batch.forecast(
                    r,
                    dict(
                        reach_bps=10000,
                        success_bps=10000,
                        cost_cents=0,
                        avoided_cents=0,
                    ),
                )["remaining"],
                0,
            )
            with self.assertRaises(ValueError):
                payer_portfolio.invoice(r, {}, self.t)
            f = next(path.glob("*.parquet"))
            (path / "duplicate.parquet").write_bytes(f.read_bytes())
            m["parts"]["duplicate.parquet"] = batch.fingerprint(f)
            with self.assertRaises(ValueError):
                batch.aggregate(path, m)
