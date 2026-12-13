import os, json, unittest, tempfile, datetime as dt, base64
from unittest.mock import patch
from pathlib import Path
from importlib.util import find_spec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import billing, launch, iq_evidence, iq_qualification as qa, iq_validation, iq_train
from cms_v28 import digest, ARCHIVE, SEGMENTS
from test_intelligence import examples


def records():
    rows = []
    for i in range(12):
        body = (
            "example finding " + ("confirmed" if i % 2 == 0 else "unverified") + str(i)
        )
        rows.append(
            dict(
                patient=str(i),
                body=body,
                annotator="A",
                reviewer="B",
                split="train" if i < 8 else "test",
                group="PT",
                affirmed=(
                    [] if i % 2 else [dict(page=1, offset=0, length=15, code="DEMO-A")]
                ),
            )
        )
    return rows


def encoded(b):
    return base64.b64encode(b).decode()


class Launch(unittest.TestCase):
    def setUp(self):
        self.today = dt.date(2026, 12, 13)
        self.policy = dict(owner="a", reviewer="b", minimum=1)

    def test_risk(self):
        rows = {
            "member": dict(
                segment=SEGMENTS[0], scores=dict.fromkeys(SEGMENTS, 5000), hcc=["HCC38"]
            )
        }
        a = dict(archive=ARCHIVE, cohort="fixture", results=rows)
        ref = dict(self.policy, cohort="fixture", results=json.loads(json.dumps(rows)))
        self.assertEqual(qa.qualify("Risk", a, ref)["scores"], 9)
        rows["member"]["scores"][SEGMENTS[-1]] += 1
        with self.assertRaises(ValueError):
            qa.qualify("Risk", a, ref)
        ref["results"] = {}
        with self.assertRaises(ValueError):
            qa.qualify("Risk", a, ref)

    def test_quality(self):
        common = dict(plan="P", period="2026", segment="ACO", versions="fixture")
        rows = {str(i): {"Q": v} for i, v in enumerate(["Gap", "Met", "Excluded"])}
        a = dict(common, members=[dict(key=k, measures=v) for k, v in rows.items()])
        ref = dict(common, **self.policy, results=rows, measures=["Q"])
        self.assertEqual(qa.qualify("Quality", a, ref)["cases"], 3)
        rows["2"]["Q"] = "Gap"
        with self.assertRaises(ValueError):
            qa.qualify("Quality", a, ref)

    def test_clinical(self):
        report = iq_validation.evaluate(records(), examples()["iq_library"])
        policy = dict(
            self.policy,
            groups=["PT"],
            dataset=report["dataset"],
            library=report["model"]["library"],
            precision_bps=9000,
            recall_bps=9500,
        )
        self.assertTrue(qa.qualify("Integrity", report, policy)["matched"])
        report["metrics"]["PT"]["hits"] = 0
        with self.assertRaises(ValueError):
            qa.qualify("Integrity", report, policy)

    @unittest.skipUnless(find_spec("torch"), "optional isolated training environment")
    def test_teacher(self):
        report = iq_train.train(records(), examples()["iq_library"])
        self.assertEqual(report["training"]["examples"], 8)
        self.assertEqual(report["metrics"]["overall"]["documents"], 4)
        self.assertEqual(digest(report["model"]), report["model_digest"])
        self.assertNotIn("example finding", json.dumps(report))

    def test_release(self):
        key = Ed25519PrivateKey.generate()
        env = {
            "MEDOPS_PRODUCTS_" + p.upper(): "Revenue,Integrity" for p in billing.PLANS
        }
        env.update(
            EDI_GUIDES="270,276,837P",
            IMAGE="image@sha256:" + "a" * 64,
            AUTOMATION_TENANT="fixture",
            MEDOPS_IQ_AUTHORITY=encoded(key.public_key().public_bytes_raw()),
            EDI_AUTHORITY=encoded(os.urandom(32)),
            MEDOPS_SLO_AUTHORITY=encoded(os.urandom(32)),
        )
        with patch.dict(os.environ, env), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "external"
            launch.scaffold(root)
            with self.assertRaises(FileExistsError):
                launch.scaffold(root)
            self.assertEqual(len(launch.check_iq(root, self.today)), 2)
            self.assertIn("837P-277CA.pdf", launch.inventory(root)["missing"])
            (root / "837P-277CA.pdf").write_bytes(b"%PDF-synthetic")
            self.assertIn("837P-277CA.pdf", launch.inventory(root)["proposed_sha256"])
            installed = {}
            for product in launch.products():
                path = root / "iq" / product
                scope = json.loads((path / "scope.json").read_text())
                self.assertFalse(scope["approved"])
                scope.update(
                    approved=True,
                    scope="fixture",
                    issued="2026-12-01",
                    expires="2027-01-01",
                )
                (path / "scope.json").write_text(json.dumps(scope))
                for k in iq_evidence.SHARED + iq_evidence.PRODUCTS[product]:
                    (path / (k + ".pdf")).write_bytes(b"%PDF-" + k.encode())
                if product == "Integrity":
                    report = iq_validation.evaluate(records(), examples()["iq_library"])
                    ref = dict(
                        self.policy,
                        groups=["PT"],
                        dataset=report["dataset"],
                        library=report["model"]["library"],
                        precision_bps=9000,
                        recall_bps=9500,
                    )
                    launch.save(
                        path / "qualification.json", qa.qualify(product, report, ref)
                    )
                raw = json.dumps(iq_evidence.assemble(path)).encode()
                packet = dict(payload=encoded(raw), signature=encoded(key.sign(raw)))
                launch.save(path / "signed.json", packet)
                installed[product] = dict(packet=packet)
            self.assertEqual(launch.check_iq(root, self.today, installed), [])
            self.assertTrue(launch.check_iq(root, self.today, {}))
            self.assertTrue(launch.check_iq(root, dt.date(2027, 1, 1)))
            (root / "iq/Integrity/terminology.pdf").write_bytes(b"%PDF-changed")
            self.assertEqual(len(launch.check_iq(root, self.today)), 1)

    def test_partner_chart(self):
        import commission

        with patch.dict(
            os.environ,
            FHIR_CHECK_EOB="E",
            FHIR_CHECK_DOCUMENT="D",
            AUTOMATION_TENANT="tenant",
            PAYER_URL="https://example.invalid",
            PAYER_TOKEN="fixture",
        ), patch("specialist.fetch", return_value=dict(status="active")), patch(
            "chart_intelligence.inline", return_value={"body": "synthetic"}
        ) as inline, patch(
            "commission.get",
            return_value=dict(ready=True, capabilities=["eligibility", "appeal"]),
        ):
            commission.partners()
            inline.assert_called_once_with(
                "tenant", dict(ehr="Default", name="E"), dict(document="D")
            )
            inline.return_value = {"body": " "}
            with self.assertRaises(ValueError):
                commission.partners()
