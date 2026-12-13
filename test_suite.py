import datetime as dt, json, os, unittest, uuid
from unittest.mock import patch, Mock
from test_app import main, d
import suite, payer, specialist


class Suite(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 1, 10)
        self.s = d.blank()
        self.tenant = uuid.uuid4().hex
        self.policy = dict(
            payer="Sample",
            procedure="T1",
            units="3",
            start="2026-01-01",
            end="2026-12-31",
            auth="Required",
            rate="100",
            source="Schedule",
            version="1",
        )
        self.service = dict(
            name="line1",
            payer="Sample",
            procedure="T1",
            units="2",
            service="2026-01-10",
            specialty="PT",
            eligibility="Verified",
            records="Complete",
        )
        self.line = dict(
            self.service, paid="110", other="0", responsibility="20", balance="0"
        )
        self.act("publish_rule", self.policy)
        config = patch.dict(
            os.environ,
            dict(
                PAYER_ENABLED="yes",
                PAYER_URL="https://partner.invalid",
                PAYER_TOKEN="test",
                PAYER_TENANT=self.tenant,
                MEDOPS_STATUS="enabled",
                MEDOPS_AUTH="enabled",
            ),
        )
        config.start()
        self.addCleanup(config.stop)

    def act(self, a, p, actor="staff"):
        suite.apply(self.s, a, p, self.t, actor, self.tenant, True)

    def test_audit(self):
        self.act("audit_batch", dict(batch=json.dumps([self.line])))
        x = self.s["audits"][0]
        self.assertEqual(x["gap"], 7000)
        p = dict(id=x["id"], check="Verified", owner="A", due="2026-02-01")
        with self.assertRaises(ValueError):
            self.act("audit_open", p)
        self.act("publish_rule", dict(self.policy, rate="110", version="2"))
        with self.assertRaises(ValueError):
            self.act("audit_open", p, "reviewer")
        self.act("audit_refresh", p)
        self.act("audit_open", p, "reviewer")
        r = self.s["items"][0]
        self.assertEqual(r["amount"], 9000)
        with self.assertRaises(ValueError):
            self.act("audit_open", p, "reviewer")
        self.act(
            "team_appeal",
            dict(
                id=r["id"],
                coding="lines",
                records="EOB",
                policy="2026",
                correction="adjust",
            ),
        )
        self.assertIn("Schedule", r["proof"])
        self.assertEqual(len(list(specialist.tasks(self.s, self.t))), 4)

    def test_audit_atomic(self):
        with self.assertRaises(ValueError):
            self.act("audit_batch", dict(batch=json.dumps([self.line, self.line])))
        self.assertFalse(self.s["audits"])

    def test_authorization(self):
        self.act("screen", self.service)
        r = self.s["screens"][0]
        p = dict(id=r["id"], reference="R1", check="Authorized")
        self.assertTrue(suite.evaluate(self.s, r, self.t))
        with self.assertRaises(ValueError):
            self.act("auth_send", p)
        self.act("auth_send", p, "reviewer")
        req = r["requests"][0]
        now = dt.datetime(2026, 1, 10)
        payer.update(r, dict(action="start", request=req["id"]), now)
        with patch("payer.requests.post") as post:
            post.return_value = Mock(status_code=200)
            post.return_value.json.return_value = dict(
                id=req["id"], kind="authorization", state="accepted", receipt="OK"
            )
            result = payer.request(r, True)
            self.assertEqual(post.call_args.kwargs["json"]["units"], 2)
        payer.update(r, dict(action="result", request=req["id"], **result), now)
        self.assertTrue(suite.evaluate(self.s, r, self.t))
        self.act(
            "auth_record",
            dict(
                p, decision="Approved", units="2", start="2026-01-01", end="2026-01-31"
            ),
        )
        p["check"] = "Verified"
        with self.assertRaises(ValueError):
            self.act("auth_review", p)
        self.act("auth_review", p, "reviewer")
        self.assertFalse(suite.evaluate(self.s, r, self.t))
        self.act("publish_rule", dict(self.policy, version="2"))
        self.assertIn("Policy changed since review", suite.evaluate(self.s, r, self.t))

    def test_model(self):
        for i in range(20):
            self.act(
                "screen",
                dict(
                    self.service,
                    name=str(i),
                    records="Missing" if i % 2 else "Complete",
                ),
            )
            r = self.s["screens"][-1]
            self.act(
                "outcome",
                dict(
                    id=r["id"], outcome="Denied" if i % 2 else "Paid", eob="e" + str(i)
                ),
            )
        self.assertIsNone(r["risk"])
        self.t += dt.timedelta(days=1)
        self.act("screen", dict(self.service, records="Missing"))
        self.assertGreater(self.s["screens"][-1]["risk"]["score"], 70)

    def test_status(self):
        d.apply(
            self.s,
            "new",
            dict(
                name="Test",
                amount="180",
                payer="Sample",
                reason="Underpayment",
                owner="A",
                due="2026-02-01",
            ),
            self.t,
        )
        r = self.s["items"][0]
        r["state"] = "Filed"
        self.act(
            "follow_schedule",
            dict(
                id=r["id"],
                days="1",
                mode="Automatic",
                reference="ref",
                check="Authorized",
            ),
        )
        then = self.t + dt.timedelta(days=1)
        self.assertTrue(suite.tick(self.s, then, self.tenant, True))
        self.assertFalse(suite.tick(self.s, then, self.tenant, True))
        x = r["requests"][0]
        self.assertEqual(x["kind"], "status")
        now = dt.datetime(2026, 1, 11)
        payer.update(r, dict(action="start", request=x["id"]), now)
        payer.update(
            r, dict(action="result", request=x["id"], result="paid", receipt="P1"), now
        )
        self.assertEqual(r["paid"], 0)
        self.assertFalse(r["follow"]["auto"])

    def test_fee_credit(self):
        def change(a, p):
            return main.change(self.tenant, "review", a, p)[0]

        r = main.change(self.tenant, "review")[0]["items"][0]
        rid = r["id"]
        change("fee_terms", dict(id=rid, plan="Growth", contract="A", baseline="10"))
        change(
            "remit",
            dict(
                edi="ST*835*101~BPR*I*100*C*ACH~TRN*1*ABC123*ORIGIN~CLP*PT-100*1*200*100~SE*5*101~"
            ),
        )
        change("allocate", dict(id=rid, trace="ABC123", check="Verified"))
        row = change("fee_issue", dict(id=rid, check="Verified"))["items"][0]
        self.assertEqual(row["fees"][0]["cents"], 900)
        with self.assertRaises(ValueError):
            change("fee_issue", dict(id=rid, check="Verified"))
        change("reverse", dict(id=rid, ref=row["receipts"][0], reason="returned"))
        s = change("fee_issue", dict(id=rid, check="Verified"))
        self.assertEqual(s["items"][0]["fees"][-1]["cents"], -900)
        self.assertEqual(
            sum(
                b["recovered"]
                for b in suite.dashboard(s, self.t, self.tenant)["benchmarks"]
            ),
            sum(x["paid"] for x in s["items"]),
        )

    def test_registered_profile(self):
        with patch.dict(
            os.environ,
            FHIR_TENANT=self.tenant,
            FHIR_EPIC_URL="https://approved.invalid",
            FHIR_EPIC_TOKEN="fake",
        ), patch("specialist.requests.get") as get:
            self.assertFalse(specialist.connections("other"))
            get.return_value.json.return_value = dict(
                resourceType="ExplanationOfBenefit",
                id="TEST",
                status="active",
                insurer={"display": "Sample"},
                patient={"display": "ignore"},
            )
            value = specialist.fetch(
                dict(connection="Epic", source="TEST"), self.tenant
            )
            self.assertNotIn("patient", value)
            self.assertEqual(
                get.call_args.args[0],
                "https://approved.invalid/ExplanationOfBenefit/TEST",
            )
            with self.assertRaises(KeyError):
                specialist.fetch(dict(connection="Epic", source="TEST"), "other")

    def test_policy_feed(self):
        tenant = self.tenant
        proposal = dict(self.policy, version="3", limit="8")
        del proposal["units"]
        p = dict(batch=json.dumps([proposal]))
        s, _ = main.change(tenant, "policy-feed", "policy_import", p, key="policy")
        self.assertFalse(s.get("rules"))
        s, _ = main.change(
            tenant,
            "reviewer",
            "policy_review",
            dict(id=s["proposals"][0]["id"], result="Publish"),
        )
        self.assertEqual(s["rules"][0]["limit"], 8)
        s, _ = main.change(tenant, "policy-feed", "policy_import", p, key="another")
        self.assertEqual(len(s["proposals"]), 1)
        self.assertFalse(suite.dashboard(s, self.t, tenant)["proposals"])
        with self.assertRaises(ValueError):
            main.change(
                tenant,
                "policy-feed",
                "policy_import",
                dict(batch=json.dumps([dict(proposal, rate="999")])),
            )
