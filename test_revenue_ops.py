import unittest, json, datetime as dt, uuid, os, base64, copy
from unittest.mock import patch
from pathlib import Path
from flask import Flask
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_app import main
from cms_v28 import digest
import denial_model as model, lab_revenue as lab, revenue_api as api, revenue_portfolio as rp, revenue_flow as flow, revenue_assurance as assurance, revenue_partner as partner


def encode(b):
    return base64.b64encode(b).decode()


class Revenue(unittest.TestCase):
    def setUp(self):
        self.tenant = uuid.uuid4().hex
        self.actor = "Intake"
        self.roles = ["admin"]
        self.today = dt.datetime.now(dt.timezone.utc).date().isoformat()
        self.rates = lab.HEADER + lab.rates(0)
        self.client = main.app.test_client()
        self.identity = lambda: (self.tenant, self.actor, self.roles)
        fake = patch.object(main, "identity", side_effect=self.identity)
        fake.start()
        self.addCleanup(fake.stop)

    def post(self, data, status=200):
        response = self.client.post("/revenue", json=data)
        self.assertEqual(response.status_code, status, data.get("op"))
        return response.json

    def start(self):
        return dict(lab.fixture(0, self.today), rates=self.rates, op="create", rev=0)

    def test_full_route(self):
        result = self.post(self.start())
        self.post(dict(self.start(), id="duplicate"), 409)
        seen = []
        for step in range(25):
            s = result["case"]
            k = s["state"]
            seen.append(k)
            if k == "Closed":
                break
            base = dict(rev=result["rev"], id=s["id"])
            if k.endswith("review"):
                cmd = dict(
                    base,
                    op="approve",
                    data=dict(
                        ticket="Reviewed",
                        performed=True,
                        verified=True,
                        agreed=True,
                        months=1,
                        consent="OK",
                    ),
                )
                self.actor = "Intake"
                self.post(cmd, 422)
                self.actor = "Reviewer"
                result = self.post(cmd)
                self.post(cmd, 409)
            else:
                job = self.post(dict(base, op="pull"))["request"]
                self.assertEqual(job, flow.outbound(s))
                if k == "Authorization":
                    r = dict(key=job["key"], receipt="pending", status="Pending")
                    result = self.post(
                        dict(base, op="receive", response=r, rates=self.rates)
                    )
                    base["rev"] = result["rev"]
                    self.assertEqual(self.post(dict(base, op="pull"))["request"], job)
                r = dict(
                    lab.reply(s, k, False, 1000), key=job["key"], receipt=f"Proof{step}"
                )
                cmd = dict(base, op="receive", response=r, rates=self.rates)
                if k == "Claim":
                    self.post(dict(cmd, response=dict(r, matched_deposits=0)), 422)
                self.post(dict(cmd, response=dict(r, key="wrong")), 422)
                result = self.post(cmd)
                self.assertTrue(self.post(cmd)["replay"])
                self.post(dict(cmd, response=dict(r, status="Rejected")), 409)
        self.assertTrue(
            {"Call", "Chart", "Appeal", "Collection", "Writeback"} <= set(seen)
        )
        self.assertEqual(s["state"], "Closed")
        self.assertEqual(s["recovered"], 1000)
        self.assertEqual(s["paid"] + s["collected"], s["allowed"])
        self.tenant = "Other" + self.tenant
        self.post(dict(op="get", id=s["id"]), 404)
        self.roles = ["reader"]
        self.post(self.start(), 403)

    def test_signed_route(self):
        app = Flask("test-revenue")
        api.install(app, main.db, self.identity, lambda _: ["Revenue"], True)
        self.client = app.test_client()
        key = Ed25519PrivateKey.generate()
        p = dict(
            payer="Plan0",
            rates_hash=digest(self.rates),
            operations=["pull", "create", "receive"],
            sites=["Site0"],
            ehrs=["EHR0"],
            route="Route",
            channels=["Eligibility"],
            partner_key=encode(key.public_key().public_bytes_raw()),
            endpoint="https://example.invalid",
        )
        with patch.dict(os.environ, {"MEDOPS_REVENUE_RELEASE": ""}):
            self.post(self.start(), 403)
        with patch.object(api, "release", return_value=p):
            self.roles.append("revenue_intake")
            self.post(self.start())
            cmd = dict(id="Lab0", rev=1, op="pull")
            self.post(cmd, 403)
            self.roles = ["revenue_partner"]
            req = self.post(cmd)["request"]
            signed = json.dumps(
                dict(
                    tenant=self.tenant,
                    id="Lab0",
                    route="Route",
                    response=dict(
                        key=req["key"], receipt="Reply", status="Unavailable"
                    ),
                )
            ).encode()
            cmd.update(
                op="receive",
                rates=self.rates,
                response=dict(payload=encode(signed), signature=encode(b"x" * 64)),
            )
            self.post(cmd, 422)
            cmd["response"]["signature"] = encode(key.sign(signed))
            self.assertEqual(self.post(cmd)["case"]["state"], "Call")
            self.post(dict(op="pull", id="Lab0", rev=2), 422)

    def test_partner_query_pending(self):
        job = dict(key="K")
        m = dict(
            synthetic=False,
            request=job,
            endpoint="https://example.invalid",
            tracking="Receipt",
        )
        with patch.dict(
            os.environ,
            MEDOPS_REVENUE_URL="https://api.invalid",
            MEDOPS_PARTNER_URL=m["endpoint"],
            MEDOPS_PARTNER_TOKEN="fixture",
            MEDOPS_REVENUE_TOKEN="fixture",
        ), patch.object(
            partner, "send", side_effect=[m, {}, dict(rev=2, case=dict(state="Call"))]
        ) as f:
            partner.process("A", 1, self.rates)
            self.assertEqual(f.call_args_list[1].args[2], "GET")

    def test_holds(self):
        book = rp.ingest(self.rates)
        s = flow.create(self.start(), book, self.actor, self.today)
        r = dict(lab.reply(s, "Call", True), key=flow.outbound(s)["key"], receipt="R")
        flow.receive(s, r, book, None, self.today)
        self.assertEqual(s["state"], "Held")
        with self.assertRaises(ValueError):
            flow.outbound(s)
        p = self.start()
        p["bundle"]["entry"][1]["resource"]["beneficiary"][
            "reference"
        ] = "Patient/Other"
        self.post(p, 422)

    def test_pricing(self):
        self.assertEqual(
            sum(rp.estimate(11111, 0, 3333, 100, 20000, 4)["installments"]), 3770
        )
        with self.assertRaises(ValueError):
            rp.ingest(self.rates + lab.rates(0))
        report = json.loads(Path("web/revenue-example.json").read_text())
        result = self.post(dict(report, op="portfolio"))
        self.assertEqual(result["totals"]["gap"], 6500)
        self.assertEqual(result["totals"]["delta"], 1600)
        self.assertIsNone(result["queue"][1]["owner"])
        report["data"]["encounters"] *= 2
        self.post(dict(report, op="portfolio"), 422)
        delta = self.post(
            dict(
                op="changes",
                prior=self.rates,
                rates=lab.HEADER + lab.rates(0, amount=11000),
            )
        )
        self.assertEqual(delta[0]["fields"], ["rate"])

    def test_drift(self):
        history = [
            dict(
                id=str(i),
                payer="A",
                denied=i < 15,
                date=str(dt.date.today() - dt.timedelta(days=i)),
            )
            for i in range(90)
        ]
        self.assertTrue(rp.trends(history, str(dt.date.today()))[0]["policy_review"])
        self.assertEqual(rp.trends(history[:65], str(dt.date.today())), [])

    def test_denial(self):
        rows = []
        for i in range(80):
            m = 1 if i < 60 else 3
            rows.append(
                dict(
                    id=str(i),
                    observed=f"2025-0{m}-01",
                    filed=f"2025-0{m}-02",
                    adjudicated=f"2025-0{m}-03",
                    payer="A",
                    specialty="PT",
                    features=dict(zip(model.FLAGS, [False, False, bool(i % 2)])),
                    denied=bool(i % 2),
                )
            )
        trained = model.train(rows, "2025-02-01", "2025-04-01")
        self.assertEqual(trained["validation"]["recall"], 1)
        cmd = dict(
            op="predict",
            model=trained,
            payer="A",
            specialty="PT",
            features=rows[1]["features"],
        )
        self.assertGreater(self.post(cmd)["probability"], 0.9)
        self.assertIsNone(self.post(dict(cmd, payer="unknown"))["probability"])
        self.post(dict(cmd, features=dict(cmd["features"], denied=True)), 422)
        rows[0]["observed"] = "2025-03-01"
        with self.assertRaises(ValueError):
            model.train(rows, "2025-02-01", "2025-04-01")

    def test_clinical_reference(self):
        roster = {str(i): dict(group="PT", flagged=i == 0) for i in range(3)}
        reviews = {
            str(i): [
                dict(reviewer=k, positive=i != 2, evidence="Chart") for k in ("a", "b")
            ]
            for i in range(3)
        }
        self.assertEqual(assurance.chart_audit(roster, reviews)["PT"]["fn"], 1)
        reviews["1"][0]["positive"] = False
        with self.assertRaises(ValueError):
            assurance.chart_audit(roster, reviews)
        reviews["1"].append(dict(reviewer="c", positive=True, evidence="Note"))
        self.assertEqual(assurance.chart_audit(roster, reviews)["PT"]["disputes"], 1)
        scope = dict(
            tenant="A",
            plan="Demo",
            period="2026",
            segment="Test",
            versions=digest(["v1"]),
            start="2026-01-01",
            expires="2027-01-01",
            vendor="V",
            certificate_ref="Sample",
            license_ref="Test",
            measures=["SIM"],
        )
        a = dict(
            tenant="A",
            plan="Demo",
            period="2026",
            segment="Test",
            versions=["v1"],
            members=[
                dict(key=str(i), measures=dict(SIM=v))
                for i, v in enumerate(["Gap", "Met", "Excluded"])
            ],
        )
        b = dict(
            a,
            minimum=3,
            owner="X",
            reviewer="Y",
            measures=["SIM"],
            results={v["key"]: v["measures"] for v in a["members"]},
        )
        self.assertTrue(assurance.vendor(a, b, scope, "2026-12-01")["matched"])
        with self.assertRaises(ValueError):
            assurance.vendor(a, b, scope, "2027-01-01")

    def test_fhir(self):
        import revenue_fhir

        client = revenue_fhir.R4("https://ehr.invalid", "fixture")
        record = self.start()
        rows = {
            v["resource"]["resourceType"]: v["resource"]
            for v in record["bundle"]["entry"]
        }
        rows["Patient"]["name"] = "discard"
        book = rp.ingest(self.rates)
        with patch.object(
            client, "read", side_effect=lambda category, key: rows[category]
        ):
            raw = client.intake("A0", "C0", "P0")
            self.assertNotIn("discard", json.dumps(raw))
            s = flow.create(dict(record, bundle=raw), book, self.actor, self.today)
            s["state"] = "Chart"
            job = flow.outbound(s)
            rows["DocumentReference"] = dict(
                subject=dict(reference="Patient/P0"),
                status="current",
                docStatus="final",
                content=[{"attachment": {"data": "dGVzdA=="}}],
            )
            self.assertEqual(
                set(
                    client.documents(job, {"Note": "doc1", "Plan": "doc2"})["evidence"]
                ),
                {"Note", "Plan"},
            )
            rows["DocumentReference"]["subject"]["reference"] = "Patient/P1"
            with self.assertRaises(ValueError):
                client.documents(job, {"Note": "doc1", "Plan": "doc2"})
            s.update(state="Writeback", gap=0, adjudication="A1")
            job = flow.outbound(s)
            with patch.object(revenue_fhir.requests, "put") as put:

                def save(url, **kw):
                    self.assertEqual(kw["headers"]["If-None-Match"], "*")
                    rows["Task"] = kw["json"]
                    return type("Response", (), {"status_code": 201})

                put.side_effect = save
                self.assertEqual(client.writeback(job)["status"], "Recorded")
                client.writeback(job, lookup=True)
                self.assertEqual(put.call_count, 1)

    def test_portfolio_governance(self):
        payload = json.loads(Path("web/revenue-example.json").read_text())
        data = payload["data"]
        data.update(
            ledger=[
                dict(
                    id="T0",
                    site="Site0",
                    ehr="EHR0",
                    service="2026-01-01",
                    payer="Plan0",
                    performed=dict(SIM0=3),
                    open_balance=99,
                    writeoff=50,
                    approved_writeoff=20,
                    secondary_pending=11,
                )
            ],
            peers=[
                dict(organization=k, specialty="PT", n=20, billed=20000, paid=9000)
                for k in "ABC"
            ],
            permission="Approved",
            valid_until="2026-12-01",
        )
        result = self.post(dict(payload, op="portfolio"))
        self.assertEqual(len(result["acquisition"]["flags"][0]["reasons"]), 3)
        self.assertEqual(result["peer_groups"][0]["n"], 60)
        data["peers"].pop()
        self.assertEqual(self.post(dict(payload, op="portfolio"))["peer_groups"], [])
        data["valid_until"] = "2026-01-01"
        self.post(dict(payload, op="portfolio"), 422)

    def test_installments_and_negative_paths(self):
        book = rp.ingest(self.rates)
        s = flow.create(self.start(), book, "A", self.today)
        s.update(state="Plan review", responsibility=100)
        flow.review(
            s,
            "approve",
            dict(ticket="T", agreed=True, consent="OK", months=3),
            "B",
            self.today,
        )
        self.assertEqual(s["plan"], [34, 33, 33])

        def payment(key):
            return dict(
                status="Settled",
                key=flow.outbound(s)["key"],
                amount=s["plan"][s["index"]],
                receipt=key,
            )

        flow.receive(s, payment("X"), book, None, self.today)
        with self.assertRaises(ValueError):
            flow.receive(s, payment("Y"), book, None, self.today)
        self.assertEqual(s["collected"], 34)
        s.update(state="Authorization", evidence={}, review="OK")
        auth = dict(
            lab.reply(s, "Authorization"),
            units=0,
            key=flow.outbound(s)["key"],
            receipt="R",
        )
        flow.receive(s, auth, book, None, self.today)
        self.assertEqual(s["state"], "Held")

    def test_roi_fee(self):
        import csv

        payload = json.loads(Path("web/revenue-example.json").read_text())
        with open("docs/pilot-outcomes.csv") as f:
            examples = list(csv.DictReader(f))
        payload["data"].update(
            outcomes=[
                dict(x, case_key=x["case_key"] + str(i))
                for x in examples
                for i in range(100)
            ],
            fee_per_route=60000,
        )
        report = self.post(dict(payload, op="portfolio"))["pilot"]
        self.assertEqual(report["decision"], "HOLD")
        self.assertEqual(report["routes"]["practice1_plan1"]["after_fee"], 0)

    def test_policy_and_model_watch(self):
        import revenue_watch

        old = dict(
            tenant="T", payer="Plan0", issued="2025-01-01", sequence=1, rates=self.rates
        )
        new = dict(
            old,
            previous=digest(old),
            expires="2028-01-01",
            sequence=2,
            rates=self.rates.replace(",yes,", ",no,"),
        )
        report = revenue_watch.compare(old, new, "2026-12-01")
        self.assertEqual(report["changes"][0]["review"], "Clinical")
        with self.assertRaises(ValueError):
            revenue_watch.compare(old, dict(new, sequence=4), "2026-12-01")
        rows = [
            dict(
                id=str(i),
                observed="2025-05-01",
                filed="2025-05-02",
                adjudicated="2025-05-15",
                payer="A",
                specialty="PT",
                features=dict(zip(model.FLAGS, [False, False, bool(i % 2)])),
                denied=bool(i % 2),
            )
            for i in range(100)
        ]
        m = dict(
            cells=model.table(
                {digest(["A", "PT"]): [[100, 100 if i else 0] for i in range(8)]}
            ),
            version="v1",
            validation=dict(through="2025-04-01", brier=0.003),
        )
        self.assertFalse(revenue_watch.monitor(m, rows, self.today)[0]["hold"])
        for row in rows:
            row["denied"] = not row["denied"]
        self.assertTrue(revenue_watch.monitor(m, rows, self.today)[0]["hold"])
