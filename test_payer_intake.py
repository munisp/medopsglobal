import datetime as dt, json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch, Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cms_v28 import digest
from test_payer_program import sign, key
import payer_intake as intake


class Intake(unittest.TestCase):
    def setUp(self):
        self.a, self.b = [Ed25519PrivateKey.generate() for _ in range(2)]
        env = patch.dict(
            os.environ,
            IQ_MEDPLUM_ORIGIN="https://example.invalid",
            IQ_MEDPLUM_PROJECT="project",
            IQ_TENANT="site",
            IMAGE="test",
            IQ_CONTRACT_END="2027-01-01",
            MEDOPS_IQ_AUTHORITY=key(self.a),
            IQ_STEWARD_KEY=key(self.b),
        )
        env.start()
        self.addCleanup(env.stop)
        self.doc = json.loads(Path("web/review-examples.json").read_text())[
            "rq_import"
        ]["document"]
        self.t = dt.date(2026, 12, 1)

    def authorize(self, kind, **kw):
        return sign(
            self.a,
            dict(
                kind=kind,
                tenant="site",
                image="test",
                issued=str(self.t),
                expires="2026-12-08",
                permission=digest("permit"),
                **kw
            ),
        )

    def test_deck(self):
        d = self.doc
        d["observations"] = [
            dict(id="visit", member="M1", day="2025-03-01", event="VISIT")
        ]
        expected = {m["key"]: {"DEMO-Q": "Outside"} for m in d["plan"]["members"]}
        expected["M1"]["DEMO-Q"] = "Gap"

        def bundle():
            ref = dict(
                kind="iq-expected-v1", tenant="site", input=digest(d), results=expected
            )
            return dict(
                document=d,
                reference=sign(self.b, ref),
                authorization=self.authorize(
                    "iq-deck-v1",
                    input=digest(d),
                    reference=digest(ref),
                    year=d["plan"]["period"],
                    segment=d["plan"]["segment"],
                    rules=digest(d["rules"]),
                ),
            )

        result = intake.deck(bundle(), self.t)
        self.assertTrue(result["matched"])
        self.assertFalse(result["certified"])
        self.assertNotIn('"M1"', json.dumps(result))
        expected["M1"]["DEMO-Q"] = "Met"
        self.assertEqual(intake.deck(bundle(), self.t)["discrepancies"], 1)
        del expected["M1"]
        with self.assertRaises(ValueError):
            intake.deck(bundle(), self.t)

    def test_feed(self):
        d = self.doc
        d["observations"] = []
        obs = dict(
            resourceType="Observation",
            id="o",
            meta=dict(versionId="2"),
            subject=dict(reference="Patient/p"),
            code=dict(coding=[dict(system="urn:test", code="encounter")]),
            status="final",
            effectiveDateTime="2025-01-04",
        )
        row = dict(
            member="M1",
            patient="p",
            id="o",
            version="2",
            system="urn:test",
            code="encounter",
            event="VISIT",
            fingerprint=digest(obs),
        )

        def bundle():
            m = dict(
                kind="iq-observations-v1",
                tenant="site",
                origin="https://example.invalid",
                project="project",
                sequence=1,
                input=digest(d),
                observations=[row],
            )
            return dict(
                manifest=sign(self.b, m),
                authorization=self.authorize("iq-feed-v1", manifest=digest(m)),
                document=d,
            )

        c = Mock()
        c.read.return_value = obs
        c.project.return_value = "project"
        c.capabilities.return_value = {"Observation": {"read"}}
        data = intake.fetch(bundle(), self.t, lambda: c)
        self.assertNotIn("Patient/p", json.dumps(data))
        self.assertEqual(data["summary"]["measures"]["DEMO-Q"]["Gap"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            for _ in range(2):
                intake.publish(Path(tmp), data)
            with self.assertRaises(ValueError):
                intake.publish(Path(tmp), dict(data, manifest="bad"))
            with self.assertRaises(ValueError):
                intake.publish(Path(tmp), dict(data, sequence=3))
        with self.assertRaises(ValueError):
            intake.fetch(bundle(), dt.date(2026, 12, 8), lambda: c)
        obs["status"] = "corrected"
        with self.assertRaises(ValueError):
            intake.fetch(bundle(), self.t, lambda: c)
        obs["subject"]["reference"] = "Patient/other"
        row["fingerprint"] = digest(obs)
        with self.assertRaises(ValueError):
            intake.fetch(bundle(), self.t, lambda: c)
