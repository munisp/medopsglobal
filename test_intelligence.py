import base64, datetime as dt, json, os, tempfile, unittest, uuid
from pathlib import Path
from unittest.mock import patch
import certification as cert, enrollment, exchange, chart_intelligence as iq, population, outreach
from test_app import main, sample
from checks.chart_packet import prepare


def examples():
    return json.loads(Path("web/review-examples.json").read_text())


class Acceptance(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            EDI_GUIDES="270,837P",
            EDI_PROVIDER="stedi",
            EDI_TENANT="tenant",
            AUTOMATION_TENANT="tenant",
            EDI_USAGE="P",
            EDI_PERMIT="opaque",
            EDI_PAYER="test",
        )
        env.start()
        self.addCleanup(env.stop)

    def test_evidence(self):
        self.assertEqual(
            enrollment.DIRECTORY, "https://payers.us.stedi.com/2024-04-01/payer/"
        )
        with tempfile.TemporaryDirectory() as root:
            d = cert.template()
            now = dt.date(2026, 1, 5)
            for k, r in d["records"].items():
                r.update(tested="2026-01-01", expires="2026-02-01")
                for name in r["artifacts"]:
                    path = Path(root) / f"{k}-{name}.pdf"
                    path.write_text("%PDF-" + k + name)
                    r["artifacts"][name] = iq.digest(path.read_bytes())
            Path(root, "payer-matrix.json").write_text(json.dumps(d))
            records = cert.collect(root, now)
            self.assertIn("277CA", records["837P"]["artifacts"])
            self.assertIn("deposit", records["835"]["artifacts"])
            with self.assertRaises(ValueError):
                cert.validate(records, now, dt.date(2026, 2, 2))
            Path(root, "835-deposit.pdf").write_text("%PDF-tampered")
            with self.assertRaises(ValueError):
                cert.collect(root, now)
            os.environ["EDI_PAYER"] = "other"
            with self.assertRaises(ValueError):
                cert.collect(root, now)

    @patch("edi_release.verify", return_value={"expires": "2099-01-01"})
    @patch("enrollment.verify")
    def test_probe(self, enroll, verify):
        enroll.return_value = {"270": "SUPPORTED", "837P": "LIVE", "835": "LIVE"}
        r = cert.probe("tenant")
        s = {"certification": r}
        self.assertFalse(cert.status(s, "tenant")["issue"])
        self.assertTrue(cert.status(s, "other")["issue"])
        r["at"] -= 1801
        self.assertTrue(cert.status(s, "tenant")["issue"])
        enroll.side_effect = ValueError("mismatch")
        self.assertFalse(cert.probe("tenant")["verified"])
        with self.assertRaises(ValueError):
            cert.probe("other")
        r["at"] += 1801
        os.environ["EDI_PERMIT"] = "replacement"
        self.assertTrue(cert.status(s, "tenant")["issue"])


class Intelligence(unittest.TestCase):
    def setUp(self):
        self.tenant = uuid.uuid4().hex
        env = patch("main.issuer", "deployed")
        env.start()
        self.addCleanup(env.stop)
        self.example = examples()
        self.cid = self.act(*sample())["items"][0]["id"]

    def act(self, op, p, actor="one"):
        self.s = main.change(self.tenant, actor, op, p)[0]
        return self.s

    def chart(self):
        self.act("iq_library", dict(packet=json.dumps(self.example["iq_library"])))
        p = dict(id=self.s["libraries"][0]["id"], ticket="T", check="Verified")
        with self.assertRaises(ValueError):
            self.act("iq_publish", p)
        self.act("iq_publish", p, "two")
        d = dict(
            id=self.cid, mode="Verification", service="2025-01-01", check="Matched"
        )
        with self.assertRaises(ValueError):
            self.act("iq_chart", dict(d, packet=json.dumps(self.example["iq_chart"])))
        self.example["iq_chart"]["claim"] = "sample"
        d["packet"] = json.dumps(self.example["iq_chart"])
        self.act("iq_chart", d)
        with self.assertRaises(ValueError):
            self.act("iq_chart", d)
        return self.s["charts"][0]

    def test_round_trip(self):
        c = self.chart()
        self.assertNotIn(self.example["iq_chart"]["body"], json.dumps(self.s))
        self.assertEqual([sp["caution"] for sp in c["spans"]], [False, True, True])
        p = dict(
            id=c["id"],
            disposition="Review addition",
            ticket="C",
            packet='["Supported","Supported","Context"]',
        )
        with self.assertRaises(ValueError):
            self.act("iq_code", p)
        p["packet"] = '["Supported","Context","Context"]'
        self.act("iq_code", p, "coder")
        v = dict(id=c["id"], result="Verify", ticket="QA")
        with self.assertRaises(ValueError):
            self.act("iq_validate", v, "coder")
        self.act("iq_validate", v, "qa")
        iq.guard(self.s, self.cid)
        self.act("iq_sample", dict(mode="Mock RADV", count="1", ticket="A"))
        with self.assertRaises(ValueError):
            iq.guard(self.s, self.cid)
        v["result"] = "Discrepancy"
        with self.assertRaises(ValueError):
            self.act("iq_audit", v, "qa")
        self.act("iq_audit", v, "auditor")
        self.assertEqual(self.s["charts"][0]["state"], "Correction")
        with self.assertRaises(ValueError):
            iq.guard(self.s, self.cid)
        self.act("iq_code", p, "coder")
        self.assertEqual(
            self.s["charts"][0]["history"][0]["audit"]["result"], "Discrepancy"
        )

    def test_pending_chart_holds_approval(self):
        self.chart()
        self.act("prepare", dict(id=self.cid, proof="Chart"))
        self.act(
            "claim_review",
            dict(id=self.cid, ticket="T", specialty="PT", check="Verified"),
            "external",
        )
        with self.assertRaisesRegex(ValueError, "Resolve chart"):
            self.act("approve", dict(id=self.cid, check="Verified"), "supervisor")

    def test_inline(self):
        doc = {
            "content": [
                {
                    "attachment": dict(
                        data=base64.b64encode(b"example").decode(),
                        contentType="text/plain",
                    )
                }
            ]
        }
        ev = dict(digest=iq.digest(json.dumps(doc, sort_keys=True).encode()))
        with patch("specialist.connections", return_value={"Test": "F"}), patch(
            "clinical_links.evidence", return_value=ev
        ), patch("clinical_links.read", return_value=doc):
            case = dict(name="test", ehr="Test")
            self.assertEqual(
                iq.inline("t", case, dict(document="X"))["body"], "example"
            )
            doc.update(status="changed")
            with self.assertRaises(ValueError):
                iq.inline("t", case, dict(document="X"))

    def test_offline(self):
        with tempfile.TemporaryDirectory() as root:
            x = Path(root, "x.txt")
            x.write_text("abc")
            self.assertEqual(prepare(x, "claim", "doc")["body"], "abc")
            x = Path(root, "x.png")
            x.write_bytes(b"test")
            with patch("checks.chart_packet.run", return_value="scanned") as run:
                self.assertEqual(prepare(x, "claim", "doc")["body"], "scanned")
                self.assertEqual(run.call_args.args[0], "tesseract")

    def test_cohort(self):
        p = dict(packet=json.dumps(self.example["plan_load"]))
        self.act("plan_load", p)
        with self.assertRaises(ValueError):
            self.act("plan_load", p)
        d = population.dashboard(self.s)[0]
        self.assertTrue(d["pending"])
        rev = dict(id=d["id"], check="Verified", ticket="x")
        with self.assertRaises(ValueError):
            self.act("plan_review", rev)
        self.act("plan_review", rev, "reviewer")
        d = population.dashboard(self.s)[0]
        self.assertGreaterEqual(len(d["kpi"]), 30)
        self.assertEqual(d["kpi"]["Recapture candidates"], 3)
        self.assertEqual(d["quality"][0]["bps"], 5000)
        self.assertTrue(d["quality"][0]["review"])
        self.act("plan_follow", dict(rev, member="M1", result="Do not contact"))
        with self.assertRaises(ValueError):
            self.act("plan_follow", dict(rev, member="M1", result="Assigned"))

    def test_outreach(self):
        p = dict(company="Clinic", owner="ops", track="Practice")
        self.act("lead_add", p)
        with self.assertRaises(ValueError):
            self.act("lead_add", dict(p, company="CLINIC"))
        x = outreach.dashboard(self.s, main.today())[0]
        self.assertTrue(x["due_now"])
        fields = dict(id=x["id"], ticket="activity", due="2099-01-01")
        with self.assertRaises(ValueError):
            self.act("lead_step", dict(fields, stage="Agreement"))
        self.act("lead_step", dict(fields, stage="Do not contact"))
        self.assertFalse(outreach.dashboard(self.s, main.today())[0]["draft"])
        with self.assertRaises(ValueError):
            self.act("lead_step", dict(fields, stage="Contacted"))

    def test_roles(self):
        self.chart()
        with patch("main.identity", return_value=(self.tenant, "user", ["operator"])):
            client = main.app.test_client()
            out = client.get("/api").json["suite"]
            for key in ("intelligence", "populations", "certification", "outreach"):
                self.assertNotIn(key, out)
            for action in ("cert_refresh", "iq_chart", "plan_load", "lead_add"):
                res = client.post(
                    "/api",
                    headers={"Idempotency-Key": "1"},
                    json=dict(action=action, fields={}, rev=1),
                )
                self.assertEqual(res.status_code, 403)

    def test_observations(self):
        import cohort_build

        plan = self.example["plan_load"]
        rule = dict(
            measure="Test", denominator=["D"], numerator=["N"], exclude=["X"], minimum=1
        )
        doc = dict(
            start="2025-01-01",
            end="2025-12-31",
            rules=[rule],
            plan=plan,
            observations=[
                dict(id=str(i), member=m, day="2025-01-01", event=e)
                for i, (m, e) in enumerate(
                    [("M1", "D"), ("M1", "N"), ("M2", "D"), ("M2", "X"), ("M3", "D")]
                )
            ],
        )
        cohort = cohort_build.build(doc)
        self.assertEqual(
            [m["measures"].get("Test") for m in cohort["members"][:4]],
            ["Met", "Excluded", "Gap", None],
        )
        self.assertIsNone(cohort["members"][3]["measures"].get("Test"))

    def test_event_history(self):
        from copy import deepcopy

        current = self.example["plan_load"]
        current["reviewer"] = "admin"
        current["follow"] = []
        current["id"] = "cohort"
        prior = deepcopy(current)
        prior["period"] = "2024"
        prior["members"] = [
            dict(current["members"][0], key=str(i), next_event=i % 2 == 0)
            for i in range(30)
        ]
        self.assertEqual(
            population.report(current, [prior])["queue"][0]["estimate"], 50
        )
        prior["period"] = "2026"
        self.assertIsNone(population.report(current, [prior])["queue"][0]["estimate"])
