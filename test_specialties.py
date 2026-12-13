import json, uuid, unittest
from pathlib import Path
from unittest.mock import patch
from test_app import main
import specialties as sp
import suite, domain, exchange


def sample(disc):
    return json.loads(Path("web/specialty-examples.json").read_text())[disc]


class SpecialtyFlows(unittest.TestCase):
    def setUp(self):
        self.env = patch.object(main, "issuer", "test")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.tenant = uuid.uuid4().hex

    def act(self, name, fields, actor="author", key=None):
        self.s = main.change(self.tenant, actor, name, fields, key=key)[0]
        return self.s

    def approve(self, action, item, actor="reviewer"):
        return self.act(
            action, dict(id=item["id"], ticket="R1", check="Verified"), actor
        )

    def setup_case(self, disc="PT", adjust=None):
        self.d = sample(disc)
        if adjust:
            adjust(self.d)
        self.act("publish_rule", self.d["publish_rule"])
        self.act("profile_add", dict(packet=json.dumps(self.d["profile_add"])))
        self.approve("profile_accept", self.s["profiles"][-1])
        self.act("episode_add", dict(packet=json.dumps(self.d["episode_add"])))
        self.ep = self.s["episodes"][-1]
        self.data = self.d["visit_add"]

    def submit(self):
        return self.act(
            "visit_add", dict(id=self.ep["id"], packet=json.dumps(self.data))
        )["visits"][-1]

    def test_all_disciplines_to_financial_reversal(self):
        for disc in ("PT", "OT", "SLP", "IRF", "Sports", "Ortho"):
            with self.subTest(discipline=disc):
                self.setup_case(disc)
                visit = self.submit()
                self.assertFalse(visit["flags"])
                self.approve("visit_accept", visit)
                row = self.s["audits"][-1]
                self.assertEqual(row["gap"], 13000 if disc in ("PT", "OT") else 3000)
                self.act(
                    "audit_open",
                    dict(id=row["id"], check="Verified", owner="ops", due="2099-12-31"),
                    "analyst",
                )
                case = self.s["items"][-1]
                self.assertEqual(case["specialty"], self.ep["specialty"])
                self.assertEqual(case["visit"], visit["id"])
                cid = case["id"]
                self.act(
                    "team_appeal",
                    dict(
                        id=cid,
                        coding="test",
                        records="EOB",
                        policy="contract",
                        correction="reprice",
                    ),
                )
                self.assertIn(case["specialty"], self.s["items"][-1]["proof"])
                self.act("approve", dict(id=cid, check="Verified"), "supervisor")
                self.act("file", dict(id=cid, confirmation="test"))
                payment = dict(id=cid, amount=str(row["gap"] // 100), ref=disc)
                self.act("payment", payment, "finance", key=disc)
                self.act("payment", payment, "finance", key=disc)
                self.assertEqual(self.s["items"][-1]["state"], "Closed")
                self.act(
                    "reverse", dict(id=cid, ref=disc, reason="returned"), "treasury"
                )
                self.assertEqual(self.s["items"][-1]["paid"], 0)
        dash = suite.dashboard(self.s, main.today(), self.tenant)
        self.assertEqual({r["specialty"] for r in dash["benchmarks"]}, set(sp.NAMES))
        self.assertEqual(sum(r["recovered"] for r in dash["benchmarks"]), 0)
        with main.db() as q:
            self.assertEqual(
                q(
                    "SELECT count(*) FROM journals WHERE tenant=?", (self.tenant,)
                ).fetchone()[0],
                12,
            )

    def test_independence_and_correction(self):
        self.setup_case()
        self.data["lines"][0]["minutes"] = 22
        v = self.submit()
        self.assertIn("timed", v["flags"][0])
        with self.assertRaises(ValueError):
            self.approve("visit_accept", v)
        self.approve("visit_return", v)
        self.data["lines"][0]["minutes"] = 23
        v = self.submit()
        with self.assertRaises(ValueError):
            self.approve("visit_accept", v, "author")
        self.approve("visit_accept", v)
        with self.assertRaises(ValueError):
            self.approve("visit_accept", v)
        self.assertEqual(sp.usage(self.s, self.ep), (1, 2))

    def test_review_rechecks_capacity(self):
        self.setup_case(adjust=lambda d: d["episode_add"].update(units=2))
        first = self.submit()
        self.data.update(ref="different", service="2026-01-02")
        second = self.submit()
        self.approve("visit_accept", first)
        with self.assertRaises(ValueError):
            self.approve("visit_accept", second)
        self.assertEqual(len(self.s["audits"]), 1)

    def test_multidisciplinary_episode(self):
        def update(d):
            ep = d["episode_add"]
            ep["disciplines"]["SLP"] = ep["disciplines"]["OT"]
            ep["visits"] = 1
            d["profile_add"]["codes"].update(sample("SLP")["profile_add"]["codes"])

        self.setup_case("OT", update)
        self.approve("visit_accept", self.submit())
        self.act(
            "publish_rule", dict(sample("SLP")["publish_rule"], payer=self.ep["payer"])
        )
        self.data = sample("SLP")["visit_add"]
        self.assertIn("Episode benefit exhausted", self.submit()["flags"])

    def test_rules_changed(self):
        self.setup_case()
        v = self.submit()
        newer = dict(self.d["profile_add"], version="V2")
        self.act("profile_add", dict(packet=json.dumps(newer)))
        profile = self.s["profiles"][-1]
        with self.assertRaises(ValueError):
            self.approve("profile_accept", profile, "author")
        self.approve("profile_accept", profile)
        with self.assertRaises(ValueError):
            self.approve("visit_accept", v)

    def test_daily_timing_limits(self):
        self.setup_case()
        for mins, n in [(7, 0), (8, 1), (22, 1), (23, 2), (37, 2), (38, 3), (53, 4)]:
            self.data["lines"][0].update(minutes=mins, units=max(1, n))
            self.assertEqual(
                bool(sp.evaluate(self.s, self.ep, self.data)["flags"]), n == 0
            )
        self.data["lines"][0].update(minutes=38, units=3, assistant=True, modifiers=[])
        self.data["lines"] *= 2
        issues = " ".join(self.submit()["flags"])
        for term in ("GP", "CQ", "cumulative", "assistant_review"):
            self.assertIn(term, issues)

    def test_sports_and_orthopedics(self):
        self.setup_case(
            "Sports", lambda d: d["episode_add"].update(coverage="Workers comp")
        )
        self.data["records"] = {}
        flags = " ".join(self.submit()["flags"])
        for key in ("drug", "dose", "injury", "jurisdiction", "carrier"):
            self.assertIn(key, flags)
        self.setup_case(
            "Ortho", lambda d: d["episode_add"].update(coverage="Secondary")
        )
        self.data["records"].update(prior_surgery="2025-12-01", prior_code="DEMOORTHO")
        self.data["lines"][0].update(bilateral=True, assistant=True)
        flags = " ".join(self.submit()["flags"])
        for key in ("global period", "bilateral", "assistant", "primary_eob"):
            self.assertIn(key, flags)

    def test_pair_and_no_unknown_code(self):
        def update(d):
            cfg = d["profile_add"]
            cfg["codes"]["ALT"] = cfg["codes"]["DEMOPT"]
            cfg["pairs"] = [["DEMOPT", "ALT"]]

        self.setup_case(adjust=update)
        self.act("publish_rule", dict(self.d["publish_rule"], procedure="ALT"))
        self.data["lines"].append(dict(self.data["lines"][0], procedure="WRONG"))
        with self.assertRaises(ValueError):
            self.submit()
        self.data["lines"][-1]["procedure"] = "ALT"
        self.assertIn("bundled", " ".join(self.submit()["flags"]))

    def test_fhir_and_screen(self):
        self.setup_case()
        self.act(
            "fhir",
            dict(
                resource=json.dumps(
                    dict(
                        resourceType="ExplanationOfBenefit",
                        status="active",
                        id="eob",
                        insurer=dict(display="Demo PT"),
                    )
                ),
                specialty="PT",
                owner="staff",
                reason="Eligibility",
                due="2099-01-01",
                amount="20",
            ),
        )
        self.act(
            "screen",
            dict(
                name="S",
                specialty="PT",
                service="2026-01-01",
                payer="Demo PT",
                procedure="DEMOPT",
                units="1",
                eligibility="Verified",
                records="Complete",
            ),
        )
        out = main.display(self.s, self.tenant)["suite"]
        for key in ("claims", "screens"):
            self.assertEqual(out[key][0]["specialty"], "Physical therapy")

    def test_manual_approval_bound_to_draft(self):
        self.act(
            "new",
            dict(
                name="ref",
                payer="Plan",
                amount="10",
                reason="Authorization",
                due="2099-01-01",
                owner="team",
            ),
        )
        cid = self.s["items"][0]["id"]
        self.act("prepare", dict(id=cid, proof="original"))
        p = dict(id=cid, check="Verified", specialty="PT", ticket="file1")
        with self.assertRaises(ValueError):
            self.act("approve", p, "admin")
        with self.assertRaises(ValueError):
            self.act("claim_review", p)
        self.act("claim_review", p, "specialist")
        self.act("prepare", dict(id=cid, proof="amended"))
        with self.assertRaises(ValueError):
            self.act("approve", p, "admin")
        self.act("claim_review", p, "specialist")
        self.act("approve", p, "admin")
        self.assertEqual(self.s["items"][0]["state"], "Approved")

    def test_component_pricing(self):
        def adjust(d):
            d["profile_add"]["codes"]["DEMOPT"]["pricing"] = dict(
                expense_cents=4000, subsequent_expense_bps=5000, assistant_bps=8500
            )

        self.setup_case(adjust=adjust)
        self.data["lines"][0].update(assistant=True, modifiers=["GP", "CQ"])
        self.data["records"].update(
            assistant_review="R", assistant_minutes="M", modifier_review="C"
        )
        self.approve("visit_accept", self.submit())
        self.assertEqual(self.s["audits"][0]["expected"], 15300)
        self.act("publish_rule", dict(self.d["publish_rule"], version="V2", rate="110"))
        self.act("audit_refresh", dict(id=self.s["audits"][0]["id"]))
        self.assertEqual(self.s["audits"][0]["expected"], 17000)

    @patch("exchange.inspect", return_value=("837P", [], None))
    @patch("exchange.post")
    def test_external_specialty_gate(self, post, inspect):
        import os

        with patch.dict(
            os.environ,
            EDI_USAGE="P",
            EDI_ENABLED="1",
            EDI_LIVE="authorized",
            EDI_ENROLLMENT="ref",
            EDI_PAYER="P",
            EDI_PROVIDER="partner",
            EDI_URL="https://invalid.test",
            EDI_KEY="demo",
            EDI_VALIDATOR="https://invalid.test",
            EDI_VALIDATOR_KEY="demo",
            EDI_RULESET="r1",
        ):
            raw = "synthetic"
            post.return_value = dict(
                valid=True,
                sha256=exchange.sha(raw),
                kind="837P",
                payer="P",
                ruleset="r1",
                companionGuide=True,
                ncci=True,
                medicalNecessity=True,
                payerEdits=True,
            )
            with self.assertRaises(ValueError):
                exchange.transmit("uid", "837P", raw, exchange.route())
            self.assertEqual(post.call_count, 1)

    def test_practice_isolation_and_costs(self):
        self.act(
            "practice_setup",
            dict(brand="Example", color="#116688", payer="Test", reference="SOW"),
        )
        self.act(
            "practice_evidence",
            dict(step="Coding", reference="E", expires="2099-12-31"),
        )
        evidence = self.s["practice"]["evidence"][0]
        with self.assertRaises(ValueError):
            self.approve("practice_sign", evidence, "author")
        self.approve("practice_sign", evidence)
        with self.assertRaises(ValueError):
            self.act("practice_setup", dict(brand="Other"))
        self.act(
            "practice_cost",
            dict(
                period="2025-01",
                revenue="1500",
                hourly="50",
                minutes="540",
                direct="150",
                reference="P",
            ),
        )
        d = main.display(self.s, self.tenant)["suite"]["practice"]
        self.assertEqual(d["periods"][0]["profit"], 90000)
        self.assertNotIn("Coding", d["missing"])
        self.assertNotIn(
            "brand", suite.practice.dashboard(domain.blank(), main.today())
        )

    def test_feed_requires_approval(self):
        profile = sample("PT")["profile_add"]
        p = dict(batch=json.dumps(dict(profiles=[profile], rules=[])))
        self.act("policy_import", p, "policy-feed")
        self.act("policy_import", p, "policy-feed")
        self.assertEqual(len(self.s["profiles"]), 1)
        self.assertIsNone(sp.profile(self.s, profile, "2026-01-01"))
        self.approve("profile_accept", self.s["profiles"][0])
        self.assertIsNotNone(sp.profile(self.s, profile, "2026-01-01"))
        profile["source"] = "changed"
        with self.assertRaises(ValueError):
            self.act(
                "policy_import",
                dict(batch=json.dumps(dict(profiles=[profile], rules=[]))),
                "policy-feed",
            )

    def test_onboarding_hold_and_redaction(self):
        import os, autonomy
        from datetime import timedelta

        self.act(
            "practice_setup",
            dict(brand="Test", payer="P", color="#119900", reference="S"),
        )
        self.act(
            "practice_cost",
            dict(
                period="2025-01",
                revenue="900",
                hourly="50",
                minutes="60",
                direct="100",
                reference="PRIV",
            ),
        )
        with patch("main.identity", return_value=(self.tenant, "reader", ["reader"])):
            res = main.app.test_client().get("/api")
            self.assertEqual(set(res.json["suite"]["practice"]), {"brand", "color"})

        def hold(day):
            with main.db() as q, patch.dict(os.environ, MODE="deployed", EDI_PAYER="P"):
                return any(
                    "onboarding" in x
                    for x in autonomy.status(q, self.tenant, self.s, str(day))["issues"]
                )

        t = main.today()
        self.assertTrue(hold(t))
        for step in suite.practice.STEPS:
            self.act(
                "practice_evidence",
                dict(step=step, reference="REF", expires=str(t + timedelta(days=1))),
            )
            self.approve("practice_sign", self.s["practice"]["evidence"][-1])
        self.assertFalse(hold(t))
        self.assertTrue(hold(t + timedelta(days=1)))
