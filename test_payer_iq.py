import base64, datetime as dt, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import payer_iq as service, payer_study as study, iq_bridge, iq_qualification
from cms_v28 import digest
import payer_origin


def cohort(n=300):
    sample = json.loads(Path("web/review-examples.json").read_text())["plan_load"]
    sample["members"] = [
        dict(
            sample["members"][i % 12],
            key=f"M{i}",
            measures={"DEMO-Q": study.LABELS["Quality"][i % 3]},
        )
        for i in range(n)
    ]
    return sample


class Protocol(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        env = patch.dict(
            os.environ,
            IMAGE="registry/iq@sha256:" + "a" * 64,
            MEDOPS_IQ_AUTHORITY=base64.b64encode(
                self.key.public_key().public_bytes_raw()
            ).decode(),
        )
        env.start()
        self.addCleanup(env.stop)
        self.day = dt.date(2026, 12, 1)
        self.plan = cohort()
        steward = Ed25519PrivateKey.generate()
        os.environ["IQ_STEWARD_KEY"] = base64.b64encode(
            steward.public_key().public_bytes_raw()
        ).decode()

        def attest(classification):
            raw = json.dumps(
                dict(
                    kind="iq-source-v1",
                    tenant="site",
                    cohort=digest(self.plan),
                    classification=classification,
                    permitted_use="validation",
                    source="fixture",
                    issued=str(self.day),
                    expires="2027-01-01",
                )
            ).encode()
            return dict(
                payload=base64.b64encode(raw).decode(),
                signature=base64.b64encode(steward.sign(raw)).decode(),
            )

        self.attest = attest
        self.grant = dict(
            roster={k: k for k in payer_origin.ROLES},
            provenance=attest("retrospective"),
        )

        self.s = None
        self.act(
            "open",
            "sponsor",
            cohort=self.plan,
            product="Quality",
            target="DEMO-Q",
            protocol="fixture",
            **self.grant,
        )

        for stage in ("protocol", "permitted_use", "licensing", "security", "recovery"):
            self.milestone(stage, 1, "verified")

    def milestone(self, stage, seq, status):
        raw = json.dumps(
            dict(
                kind="iq-program-v1",
                study=self.s["id"],
                tenant="site",
                image=os.environ["IMAGE"],
                stage=stage,
                sequence=seq,
                artifact=digest([stage, seq]),
                result=status,
                issued=str(self.day),
                expires="2027-01-01",
            )
        ).encode()
        self.act(
            "milestone",
            "compliance",
            packet=dict(
                payload=base64.b64encode(raw).decode(),
                signature=base64.b64encode(self.key.sign(raw)).decode(),
            ),
        )

    def test_negative_clinical_decision_hides_work(self):
        self.act("approve", "director", ticket="p")
        self.milestone("clinical_review", 1, "failed")
        self.assertEqual(
            study.view(self.s, "reader1", "reader1", self.day)["phase"], "Program hold"
        )
        with self.assertRaises(ValueError):
            self.act("read", "reader1", member="M1", ticket="r", label="Gap")

    def test_suspended_license_hides_work(self):
        self.act("approve", "director", ticket="p")
        self.milestone("licensing", 2, "withdrawn")
        v = study.view(self.s, "reader1", "reader1", self.day)
        self.assertEqual(v["phase"], "Program hold")
        self.assertNotIn("queue", v)
        with self.assertRaises(ValueError):
            self.act("read", "reader1", member="M1", ticket="r", label="Gap")

    def act(self, action, role, user=None, **kwargs):
        self.s = study.change(
            self.s,
            dict(action=action, **kwargs),
            user or role,
            role,
            self.day,
            "site",
            False,
        )

    def review(self):
        self.act("approve", "director", ticket="P1")
        for role in study.READERS:
            for key, value in self.s["values"].items():
                self.act(
                    "read",
                    role,
                    member=key,
                    label="Uncertain" if role == "reader2" and key == "M1" else value,
                    ticket="f-" + key,
                )
        self.assertEqual(self.s["phase"], "Adjudication")
        self.assertEqual(study.pending(self.s), ["M1"])

    def test_roster_enforced_before_first_read(self):
        self.act("approve", "director", ticket="P")
        self.assertEqual(
            study.view(self.s, "reader1", "other", self.day), dict(restricted=True)
        )
        with self.assertRaises(ValueError):
            self.act("read", "reader1", "other", member="M0", label="Met", ticket="x")
        self.assertIn("queue", study.view(self.s, "reader1", "reader1", self.day))

    def test_synthetic_holds_in_deployed_mode(self):
        self.s = None
        self.act(
            "open",
            "sponsor",
            cohort=self.plan,
            product="Quality",
            target="DEMO-Q",
            protocol="fixture",
            roster=self.grant["roster"],
            provenance=self.attest("synthetic"),
        )
        self.assertTrue(self.s["scope"]["synthetic"])
        self.review()
        self.act("resolve", "adjudicator", member="M1", label="Met", ticket="R")
        self.assertTrue(self.s["metrics"]["threshold_met"])
        self.assertEqual(self.s["phase"], "Held")

    def test_separation(self):
        with self.assertRaises(ValueError):
            self.act("approve", "director", "sponsor", ticket="x")
        self.act("approve", "director", ticket="P")
        self.act("read", "reader1", member="M0", label="Gap", ticket="T")
        for role, actor in [("reader1", "reader1"), ("reader2", "reader1")]:
            with self.assertRaises(ValueError):
                self.act("read", role, actor, member="M0", label="Met", ticket="t")
        self.s["values"]["M0"] = "Met"
        with self.assertRaises(ValueError):
            self.act("read", "reader2", member="M0", label="Met", ticket="t")

    def test_unresolved_blocks(self):
        self.review()
        self.act("resolve", "adjudicator", member="M1", label="Uncertain", ticket="r")
        self.assertEqual(self.s["phase"], "Held")
        self.assertEqual(self.s["metrics"]["unresolved"], 1)
        with self.assertRaises(ValueError):
            self.act("accept", "director", ticket="A")

    def test_provider_gate(self):
        self.review()
        self.act("resolve", "adjudicator", member="M1", label="Met", ticket="r")
        task = dict(task="T1", status="requested", due=str(self.day), documents=[])
        self.s["provider_tasks"] = {"k": task}
        self.assertTrue(
            study.view(self.s, "director", "director", self.day)["followups"][0][
                "overdue"
            ]
        )
        self.assertNotIn(
            "followups", study.view(self.s, "reader1", "reader1", self.day)
        )
        with self.assertRaises(ValueError):
            self.act("accept", "director", ticket="A")
        with self.assertRaises(ValueError):
            self.act("confirm_provider", "director", key="k", ticket="checked")
        task.update(status="completed", documents=[dict(fingerprint=digest("doc"))])
        self.act("confirm_provider", "director", key="k", ticket="checked")
        self.act("accept", "director", ticket="A")
        self.assertEqual(self.s["phase"], "Accepted")

    def test_replication(self):
        import copy, payer_replication

        self.review()
        self.act("resolve", "adjudicator", member="M1", label="Met", ticket="r")
        self.act("accept", "director", ticket="A")
        other = copy.deepcopy(self.s)
        with self.assertRaises(ValueError):
            payer_replication.compare(self.s, other, self.day)
        for k in ("values", "reviews", "resolutions"):
            other[k] = {"new" + m: v for m, v in other[k].items()}
        other["scope"].update(source=digest("source"), cohort=digest("second"))
        with self.assertRaises(ValueError):
            payer_replication.compare(self.s, other, self.day)
        for k in ("director", "adjudicator", "reader1", "reader2"):
            other["scope"]["roster"][k] = digest("independent" + k)
        result = payer_replication.compare(self.s, other, self.day)
        self.assertFalse(result["production_approved"])
        self.assertIn("qualification", result["cohorts"][1]["pending"])
        self.assertNotIn("newM1", json.dumps(result))
        other["metrics"]["cases"] += 1
        with self.assertRaises(ValueError):
            payer_replication.compare(self.s, other, self.day)

    def test_packet_binding(self):
        self.review()
        self.act("resolve", "adjudicator", member="M1", label="Met", ticket="r")
        self.assertEqual(self.s["phase"], "Decision")
        self.act("accept", "director", ticket="A")
        summary = study.report(self.s)
        self.assertNotIn('"M1"', json.dumps(summary))
        reference = dict(
            self.plan,
            owner="a",
            reviewer="b",
            minimum=300,
            results={m["key"]: m["measures"] for m in self.plan["members"]},
            measures=["DEMO-Q"],
        )
        q = iq_qualification.qualify("Quality", self.plan, reference)
        body = dict(
            product="Quality",
            approved=True,
            issued=str(self.day),
            expires="2027-01-01",
            scope=digest(summary),
            tenant="site",
            image=os.environ["IMAGE"],
            qualification=q,
            evidence={
                k: digest(k) for k in iq_bridge.SHARED + iq_bridge.PRODUCTS["Quality"]
            },
        )

        def sign(v):
            b = json.dumps(v).encode()
            return dict(
                payload=base64.b64encode(b).decode(),
                signature=base64.b64encode(self.key.sign(b)).decode(),
            )

        for change in [
            dict(scope="other"),
            dict(tenant="wrong"),
            dict(qualification=dict(q, actual="a" * 64)),
        ]:
            with self.assertRaises(ValueError):
                self.act("evidence", "compliance", packet=sign(dict(body, **change)))
        self.act("evidence", "compliance", packet=sign(body))
        self.assertEqual(
            study.view(self.s, "compliance", "compliance", dt.date(2027, 1, 1))[
                "evidence"
            ],
            "Evidence on hold",
        )
        self.act("stop", "director", ticket="pause")
        self.assertEqual(
            study.view(self.s, "director", "director", self.day)["evidence"],
            "Evidence on hold",
        )

    def test_time_limited_intake(self):
        import payer_protocol

        scope = self.s["scope"]
        end = self.day + dt.timedelta(days=10)
        raw = json.dumps(payer_protocol.manifest(scope, self.day, end)).encode()
        packet = dict(
            payload=base64.b64encode(raw).decode(),
            signature=base64.b64encode(self.key.sign(raw)).decode(),
        )
        payer_protocol.verify(scope, packet, self.day, self.grant["provenance"])
        with self.assertRaises(ValueError):
            payer_protocol.verify(scope, packet, end, self.grant["provenance"])
        with self.assertRaises(ValueError):
            payer_protocol.verify(
                dict(scope, tenant="other"), packet, self.day, self.grant["provenance"]
            )

    def test_no_reference_for_exclusions(self):
        s = self.s
        s["values"] = {
            k: "Met" if v == "Excluded" else v for k, v in s["values"].items()
        }
        s["reviews"] = {
            k: {role: dict(label=v) for role in study.READERS}
            for k, v in s["values"].items()
        }
        result = study.metrics(s)
        self.assertFalse(result["threshold_met"])
        self.assertIn("Excluded has too few reference cases", result["holds"])

    def test_risk(self):
        s = study.freeze(
            dict(
                cohort=self.plan,
                product="Risk",
                target="A",
                protocol="demo",
                **self.grant,
            ),
            "s",
            self.day,
            "site",
            False,
        )
        self.assertEqual(list(s["values"].values()).count("Flag"), 75)
        self.assertLess(study.lower(10, 10), 9000)
        self.assertGreater(study.lower(100, 100), 9000)


class PayerAPI(unittest.TestCase):
    def test_blind_api(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, MODE="demo", OIDC_ISSUER=""
        ):
            c = service.create_app(demo_db=tmp + "/test.db").test_client()

            def call(role, code=200, **p):
                r = c.post("/studies", json=p, headers={"X-Demo-Role": role})
                self.assertEqual(r.status_code, code)
                return r.json

            self.assertEqual(c.get("/api").status_code, 404)
            self.assertEqual(
                c.get("/studies", base_url="http://other").status_code, 403
            )
            first = call("sponsor", action="open")
            payload = dict(id=first["id"], revision=1, action="approve", ticket="test")
            call("sponsor", 422, **payload)
            call("director", **payload)
            call("director", 409, **payload)
            a = call(
                "reader1",
                id=first["id"],
                revision=2,
                action="read",
                member="M1",
                label="Gap",
                ticket="secret",
            )
            self.assertNotIn("M1", a["queue"])
            b = c.get("/studies", headers={"X-Demo-Role": "reader2"}).json["studies"][0]
            self.assertIn("M1", b["queue"])
            for k in (
                "distribution",
                "reviews",
                "metrics",
                "values",
                "audit",
                "report",
            ):
                self.assertNotIn(k, b)
            self.assertNotIn("secret", json.dumps(b))
