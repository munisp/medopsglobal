import base64, datetime as dt, os, json, unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import iq_bridge as iq, iq_validation, iq_evidence, cms_v28 as cms, population
from test_intelligence import examples


def b64(x):
    return base64.b64encode(x).decode()


class IQ(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 12, 1)
        self.key = Ed25519PrivateKey.generate()
        env = patch.dict(
            os.environ,
            MEDOPS_IQ_AUTHORITY=b64(self.key.public_key().public_bytes_raw()),
            IMAGE="medops@sha256:" + "a" * 64,
        )
        env.start()
        self.addCleanup(env.stop)
        self.s = dict(
            charts=[
                dict(
                    id="X",
                    claim="C",
                    digest="D",
                    state="Verified",
                    author="1",
                    coder="2",
                    reviewer="3",
                    service="2026-01-01",
                    spans=[dict(category="Diagnosis")],
                    decisions=["Supported"],
                )
            ]
        )
        self.cohort = examples()["plan_load"]
        self.cohort.update(period="2026", members=self.cohort["members"][:2])
        population.apply(
            self.s, "plan_load", dict(packet=json.dumps(self.cohort)), "A", True, self.t
        )
        self.plan = self.s["populations"][0]
        self.id = self.plan["id"]
        population.apply(
            self.s,
            "plan_review",
            dict(id=self.id, check="Verified", ticket="001"),
            "B",
            True,
            self.t,
        )

    def apply(self, op, actor="4", **fields):
        iq.apply(
            self.s,
            op,
            dict({"id": self.id, "ticket": "record"}, **fields),
            actor,
            True,
            self.t,
            "tenant",
        )

    def sign(self, obj):
        raw = json.dumps(obj).encode()
        return dict(payload=b64(raw), signature=b64(self.key.sign(raw)))

    def approve(self, product):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            for k in iq.SHARED + iq.PRODUCTS[product]:
                (path / (k + ".pdf")).write_bytes(b"%PDF-" + k.encode())
            (path / "scope.json").write_text(
                json.dumps(
                    dict(
                        tenant="tenant",
                        issued=str(self.t),
                        expires="2026-12-15",
                        product=product,
                        approved=True,
                        scope="Test",
                        image=os.environ["IMAGE"],
                    )
                )
            )
            packet = self.sign(iq_evidence.assemble(path))
        self.apply("iq_release", packet=json.dumps(packet))
        return packet

    def link(self, m="M1", product="Risk", target="A"):
        self.apply(
            "iq_link",
            member=m,
            product=product,
            target=target,
            span="1",
            chart="X",
            check="Matched",
        )

    def view(self):
        return iq.dashboard(self.s, "tenant", self.t, dict(issue="expired"))

    def test_link(self):
        self.link()
        for m in ("M1", "M2"):
            with self.assertRaises(ValueError):
                self.link(m)
        args = dict(id=self.s["iq_links"][0]["id"], decision="Accept evidence")
        with self.assertRaises(ValueError):
            self.apply("iq_decide", "5", **args)
        self.approve("Risk")
        self.approve("Integrity")
        for actor in "1234":
            with self.assertRaises(ValueError):
                self.apply("iq_decide", actor, **args)
        self.apply("iq_decide", "5", **args)
        self.assertEqual(self.view()["links"][0]["state"], "Accept evidence")
        self.s["charts"][0]["audit"] = {}
        self.assertEqual(self.view()["links"][0]["state"], "Held")
        self.s["charts"][0]["audit"]["result"] = "Supported"
        self.assertEqual(self.view()["links"][0]["state"], "Accept evidence")
        self.t = dt.date(2026, 12, 15)
        self.assertEqual(self.view()["links"][0]["state"], "Held")
        self.assertEqual(self.plan["members"], self.cohort["members"])

    def test_quality(self):
        self.link("M1", "Quality", "DEMO-Q")
        self.approve("Quality")
        self.approve("Integrity")
        self.s["charts"][0]["digest"] = "changed"
        with self.assertRaises(ValueError):
            self.apply(
                "iq_decide",
                "5",
                id=self.s["iq_links"][0]["id"],
                decision="Accept evidence",
            )
        self.apply("iq_decide", "5", id=self.s["iq_links"][0]["id"], decision="Return")

    def test_evidence(self):
        p = self.approve("Revenue")
        self.assertEqual(
            self.view()["cards"][0]["blocked"], ["current_payer_verification"]
        )
        with self.assertRaises(ValueError):
            iq.verify(p, "other", self.t)
        with patch.dict(os.environ, IMAGE="medops@sha256:" + "b" * 64):
            with self.assertRaises(ValueError):
                iq.verify(p, "tenant", self.t)
        with self.assertRaises(ValueError):
            iq.verify(dict(p, signature="broken"), "tenant", self.t)

    def reconcile(self, data):
        fingerprint = cms.digest(data)
        p = dict(
            data,
            attestation=self.sign(
                dict(kind="CMS-HCC-2026-T", tenant="tenant", digest=fingerprint)
            ),
        )
        with self.assertRaises(ValueError):
            self.apply("iq_scores", packet=json.dumps(dict(p, inputs="f" * 64)))
        self.apply("iq_scores", packet=json.dumps(p))
        self.approve("Risk")
        with self.assertRaises(ValueError):
            self.apply("iq_reconcile", decision="Reconciled", check=fingerprint)
        self.apply("iq_reconcile", "5", decision="Reconciled", check=fingerprint)
        self.assertEqual(self.plan["runs"][0]["results"][0]["delta"], 6680 - 9800)

    def test_comparison(self):
        data = dict(
            inputs="b" * 64,
            archive=cms.ARCHIVE,
            cohort=cms.digest(self.cohort),
            results={
                k: dict(
                    scores=dict.fromkeys(cms.SEGMENTS, 6680),
                    segment="COMMUNITY_NA",
                    hcc=[],
                )
                for k in ("M1", "M2")
            },
        )
        self.reconcile(data)
        with self.assertRaises(ValueError):
            cms.run(b"unrecognized", {}, {})

    @unittest.skipUnless(
        os.getenv("CMS_ARCHIVE"), "requires official CMS archive and dependencies"
    )
    def test_cms_release(self):
        people = {
            k: dict(
                dob=d,
                sex=s,
                orec=0,
                ltimcaid=0,
                nemcaid=0,
                segment="COMMUNITY_NA",
                diagnoses=[code],
            )
            for k, d, s, code in [
                ("M1", "1950-01-01", 1, "E119"),
                ("M2", "1950-01-02", 2, "I10"),
            ]
        }
        data = cms.run(
            Path(os.environ["CMS_ARCHIVE"]).read_bytes(), self.cohort, people
        )
        self.assertEqual(data["results"]["M1"]["hcc"], ["HCC38"])
        self.assertEqual(data["results"]["M2"]["scores"]["COMMUNITY_NA"], 4650)
        self.reconcile(data)

    def test_holdout(self):
        lib = examples()["iq_library"]

        def doc(i, body):
            return dict(
                patient=str(i),
                split="train" if i < 3 else "test",
                body=body,
                group="A",
                annotator="A",
                reviewer="B",
                affirmed=(
                    []
                    if i == 2
                    else [dict(page=1, offset=0, length=len(body), code="DEMO-A")]
                ),
            )

        rows = [
            doc(1, "example finding"),
            doc(2, "example finding disputed"),
            doc(3, "unrecognized phrase"),
        ]
        result = iq_validation.evaluate(rows, lib)
        self.assertEqual(result["metrics"]["overall"]["missed"], 1)
        self.assertEqual(
            iq_validation.evaluate(rows[2:], lib, result["model"])["metrics"],
            result["metrics"],
        )
        replay = iq_validation.evaluate(rows[2:], lib, result)
        self.assertEqual(replay["drift"]["overall"]["recall"], 0)
        rows[2]["patient"] = "1"
        with self.assertRaises(ValueError):
            iq_validation.evaluate(rows, lib)
