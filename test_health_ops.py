import unittest, os, json, datetime as dt, tempfile, base64, uuid
from pathlib import Path
from unittest.mock import patch, Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cms_v28 import digest
import ehr_network as ehr, health_ops as ops, transitions, risk_preview, pas_sandbox, payer_iq
from review_examples import examples


def reply(obj):
    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def iter_content(self, size):
            yield json.dumps(obj).encode()

    return Response()


class Operations(unittest.TestCase):
    def setUp(self):
        self.demo = examples()
        self.t = dt.date(2026, 12, 13)

    def test_api_all_ten(self):
        from test_app import main

        import sqlite3

        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = scratch.name + "/run.db"
        src = sqlite3.connect(os.environ["DB"])
        dst = sqlite3.connect(path)
        src.backup(dst)
        src.close()
        dst.close()
        env = patch.dict(os.environ, DB=path)
        env.start()
        self.addCleanup(env.stop)
        tenant = "training" + uuid.uuid4().hex
        with patch.object(
            main, "identity", return_value=(tenant, "operator", ["admin"])
        ):
            c = main.app.test_client()
            rev = c.get("/api").json["rev"]
            for kind, packet in self.demo.items():
                data = dict(
                    action="review_run",
                    fields=dict(kind=kind, packet=json.dumps(packet)),
                    rev=rev,
                )
                headers = {"Idempotency-Key": uuid.uuid4().hex}
                response = c.post("/api", json=data, headers=headers)
                self.assertEqual(
                    response.status_code, 200, (kind, response.json.get("error"))
                )
                rev = response.json["rev"]
                self.assertEqual(
                    c.post("/api", json=data, headers=headers).json["rev"], rev
                )
                record = response.json["suite"]["review_runs"][0]
                self.assertFalse(record["production_approved"])
                self.assertNotIn("packet", record)
            self.assertEqual(len(c.get("/api").json["suite"]["review_runs"]), 10)
        with patch.object(
            main, "identity", return_value=(tenant, "second", ["operator"])
        ):
            self.assertNotIn("review_runs", c.get("/api").json["suite"])
            self.assertEqual(
                c.post("/api", json=data, headers=headers).status_code, 403
            )

    def test_dual_control(self):
        state = {}
        p = dict(kind="Partner", packet=json.dumps(self.demo["Partner"]))
        key = ops.apply(state, "review_run", p, "A", self.t)
        q = dict(id=key, ticket="T1")
        with self.assertRaises(ValueError):
            ops.apply(state, "review_verify", q, "A", self.t)
        self.assertFalse(ops.permitted(state, "review_verify", q, ["Risk"]))
        ops.apply(state, "review_verify", q, "B", self.t)
        self.assertEqual(ops.active_brand(state, self.t)["monthly_cents"], 118500)
        self.assertFalse(ops.active_brand(state, dt.date(2028, 1, 1)))
        ops.apply(state, "review_revoke", q, "B", self.t)
        self.assertFalse(ops.active_brand(state, self.t))

    def test_eligibility_budget(self):
        self.assertFalse(ops.eligibility(self.demo["Medicaid"])["eligibility_decision"])
        self.assertEqual(ops.budget(self.demo["Budget"])["headroom_cents"], 15000)
        for k, f in [("Budget", "spent"), ("Agency", "closing")]:
            p = self.demo[k]
            p["rows"][0][f] = -1
            with self.assertRaises(ValueError):
                ops.ENGINES[k](p)

    def test_integrity(self):
        p = self.demo["Integrity"]
        self.assertEqual(ops.integrity(p)["possible_duplicates"], 1)
        p["rows"].append(dict(p["rows"][1], id="r1", reverses="P2"))
        self.assertEqual(ops.integrity(p)["net_cents"], 10000)
        p["rows"].append(dict(p["rows"][-1], id="r2"))
        with self.assertRaises(ValueError):
            ops.integrity(p)

    def test_risk(self):
        p = self.demo["Encounter"]
        self.assertEqual(ops.risk(p)["review"], 1)
        p["encounters"][0]["mode"] = "audio"
        self.assertEqual(ops.risk(p)["outcomes"]["Audio only"], 1)
        p["rows"][0]["member"] = "wrong"
        self.assertEqual(ops.risk(p)["review"], 2)
        p["rows"][1]["switched"] = True
        self.assertIn("Review switch exception", ops.risk(p)["outcomes"])

    def test_pa(self):
        p = self.demo["Authorization"]
        self.assertEqual(ops.authorization(p)["remaining_minutes"], 2880)
        p["as_of"] = "2027-01-04T12:01:00Z"
        self.assertTrue(ops.authorization(p)["overdue"])
        p.update(
            response=dict(
                resourceType="ClaimResponse",
                use="preauthorization",
                status="active",
                request=dict(reference="Claim/C"),
                patient=dict(reference="Patient/P"),
                outcome="complete",
            ),
            decision="Denied",
            decision_at=p["as_of"],
        )
        with self.assertRaises(ValueError):
            ops.authorization(p)
        p["response"]["disposition"] = "Coverage interval mismatch"
        p["reason_verified"] = True
        self.assertTrue(ops.authorization(p)["overdue"])
        p["scope"] = "drug"
        with self.assertRaises(ValueError):
            ops.authorization(p)

    def test_pas_replay(self):
        p = self.demo["Authorization"]
        p["bundle"].update(
            id="B1",
            meta={
                "profile": [
                    "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/profile-pas-request-bundle"
                ]
            },
        )
        k = Ed25519PrivateKey.generate()
        now = dt.datetime.now(dt.timezone.utc)
        policy = dict(
            packet=digest(p),
            environment="sandbox",
            tenant="demo",
            test_base="https://test.invalid",
            synthetic=True,
            valid_from=now.isoformat(),
            expires=(now + dt.timedelta(hours=1)).isoformat(),
        )
        sig = base64.b64encode(k.sign(digest(policy).encode())).decode()
        response = dict(
            resourceType="ClaimResponse",
            use="preauthorization",
            request=dict(reference="Claim/C"),
            patient=dict(reference="Patient/P"),
            outcome="queued",
        )
        post = Mock(
            return_value=reply(
                dict(
                    resourceType="Bundle",
                    type="collection",
                    entry=[dict(resource=response)],
                )
            )
        )
        with tempfile.TemporaryDirectory() as td, patch.dict(
            os.environ,
            MEDOPS_PAS_TEST_TENANT="demo",
            MEDOPS_PAS_TEST_AUTHORITY=base64.b64encode(
                k.public_key().public_bytes_raw()
            ).decode(),
        ):
            args = (p, policy, sig, Path(td), "fixture", post)
            self.assertEqual(pas_sandbox.submit(*args)["outcome"], "queued")
            with self.assertRaises(FileExistsError):
                pas_sandbox.submit(*args)
            self.assertEqual(post.call_count, 1)
            policy["environment"] = "live"
            with self.assertRaises(ValueError):
                pas_sandbox.submit(*args)

    def test_migration(self):
        p = self.demo["Migration"]
        self.assertEqual(transitions.compare(p)["totals"]["paid"], 9000)
        p["control"]["paid"] += 1
        with self.assertRaises(ValueError):
            transitions.compare(p)
        p["csv"] += p["csv"].splitlines()[1]
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            transitions.convert(p)

    def test_governance(self):
        out = ops.governance(self.demo["Governance"])
        self.assertIn("Small subgroup", out["holds"])
        self.assertIn("Missed positives increased", out["holds"])
        self.assertFalse(out["deploy"])

    def test_preview(self):
        with tempfile.TemporaryDirectory() as td:
            c = payer_iq.create_app(demo_db=td + "/db").test_client()
            fields = dict(cases=300, minutes=15, assisted=12, rate=65, fee=25000)
            r = c.post("/risk-preview", json=fields)
            self.assertEqual(r.json["net_labor_cents"], -2402500)
            self.assertGreater(r.json["introduced"], 0)
            self.assertEqual(
                c.post("/risk-preview", json=dict(fields, member="M")).status_code, 422
            )
            self.assertEqual(
                c.post(
                    "/risk-preview", json=fields, headers={"X-Demo-Role": "reader1"}
                ).status_code,
                403,
            )
            self.assertEqual(c.get("/studies").json["studies"], [])
            self.assertEqual(
                c.post(
                    "/studies", json=dict(action="open", product="Risk")
                ).status_code,
                200,
            )
            self.assertEqual(
                c.get("/studies").json["studies"][0]["scope"]["product"], "Risk"
            )

    def test_sample(self):
        sample = json.loads(Path("web/review-examples.json").read_text())["plan_load"]
        sample["members"] = [
            dict(
                sample["members"][0],
                key="M" + str(i),
                prior=["A"],
                current=["A"] if i % 2 else [],
            )
            for i in range(410)
        ]
        baseline = {m["key"]: "Flag" for m in sample["members"]}
        a = risk_preview.select(sample, baseline, "A", 300, "frozen")
        sample["members"].reverse()
        self.assertEqual(a, risk_preview.select(sample, baseline, "A", 300, "frozen"))
        self.assertEqual(len(a["baseline"]), 300)
        baseline.pop("M0")
        with self.assertRaises(ValueError):
            risk_preview.select(sample, baseline, "A", 300, "frozen")

    def test_aliases(self):
        aliases = ehr.aliases()
        self.assertEqual(len(aliases), 48)
        env = {"FHIR_TENANT": "test", "FHIR_CUSTOM_ROUTES": "SampleGateway"}
        for i, n in enumerate([*aliases, "SampleGateway"]):
            import re

            prefix = (
                "FHIR_"
                if n == "Default"
                else "FHIR_" + re.sub("[^A-Z0-9]", "", n.upper()) + "_"
            )
            env[prefix + "URL"] = f"https://example.invalid/{i}"
            env[prefix + "TOKEN"] = "test-token"
        cap = dict(
            resourceType="CapabilityStatement",
            status="active",
            fhirVersion="4.0.1",
            rest=[
                dict(
                    mode="server",
                    resource=[
                        dict(type=k, interaction=[dict(code="read")]) for k in ehr.READS
                    ],
                )
            ],
        )

        def get(url, **kw):
            self.assertFalse(kw["allow_redirects"])
            if url.endswith("/metadata"):
                return reply(cap)
            kind, key = url.split("/")[-2:]
            r = dict(resourceType=kind, id=key)
            link = dict(reference="Patient/P")
            if kind == "Appointment":
                r["participant"] = [dict(actor=link)]
            else:
                r[
                    {
                        "Coverage": "beneficiary",
                        "ExplanationOfBenefit": "patient",
                        "ClaimResponse": "patient",
                        "Task": "for",
                    }.get(kind, "subject")
                ] = link
            return reply(r)

        with patch.dict(os.environ, env), patch(
            "ehr_network.requests.get", side_effect=get
        ):
            self.assertFalse(ehr.routes("wrong"))
            for alias in [*aliases, "SampleGateway"]:
                result = ehr.verify("test", alias, "P", {k: "P" for k in ehr.READS})
                self.assertEqual(len(result["verified_reads"]), 10)
                self.assertFalse(result["validated"])
            with self.assertRaises(ValueError):
                ehr.verify("test", "Epic", "Q", {"Condition": "D"})

    def test_siu_to_schedule(self):
        from ehr_intake import siu
        import revenue_flow

        sch = ["SCH", "APT1"] + [""] * 24
        sch[11] = "^^^20261231123000-0500"
        sch[25] = "Booked"
        msg = (
            "MSH|^~\\&|Clinic|Test|RX|RX|20261201||SIU^S12|M1|T|2.5.1\r"
            + "|".join(sch)
            + "\rPID|||EXT1\r"
        )
        cw = dict(
            app="Clinic",
            facility="Test",
            external="EXT1",
            patient="P1",
            coverage=dict(
                resourceType="Coverage",
                id="C1",
                status="active",
                beneficiary={"reference": "Patient/P1"},
                payor=[{"reference": "Organization/Plan"}],
                period=dict(start="2026-01-01", end="2026-12-31"),
            ),
        )
        b = siu(msg, cw)
        self.assertNotIn("EXT1", json.dumps(b))
        self.assertEqual(revenue_flow.schedule(b)["service"], "2026-12-31")
        with self.assertRaises(ValueError):
            siu(msg.replace("Booked", "Cancelled"), cw)

    def test_encounter_to_review(self):
        from ehr_intake import intake

        job = dict(
            kind="Encounter",
            verified_modes={"V1": "audio"},
            findings=[
                dict(
                    condition="C",
                    patient="M",
                    documented=True,
                    source="chart",
                    switched=False,
                    service="2026-04-01",
                )
            ],
        )
        a = dict(
            resourceType="Condition",
            id="C",
            subject={"reference": "Patient/M"},
            code=dict(coding=[{"code": "TEST"}]),
            encounter={"reference": "Encounter/V1"},
        )
        b = dict(
            resourceType="Encounter",
            id="V1",
            status="finished",
            subject=a["subject"],
            period={"start": "2026-04-01"},
        )
        with patch.dict(
            os.environ,
            FHIR_TENANT="T",
            FHIR_EPIC_URL="https://test.invalid",
            FHIR_EPIC_TOKEN="test",
        ), patch.object(
            ehr, "discover", return_value={"advertised": ["Condition", "Encounter"]}
        ), patch.object(
            ehr, "request", side_effect=[a, b]
        ):
            out = intake("T", "Epic", job)
            self.assertEqual(ops.risk(out)["outcomes"], {"Audio only": 1})
