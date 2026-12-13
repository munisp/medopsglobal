import copy, unittest, uuid
from unittest.mock import patch
from test_app import main
import simulation_lab as lab
from lab_market import commercial
from lab_config import parameters, PRESETS
from cms_v28 import digest


def metrics(result):
    return {x["name"]: x for x in result["checks"]}


class Simulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = lab.run({"paths": 100})

    def test_reproducible(self):
        r = self.reference
        self.assertEqual(lab.run({"paths": 100})["run"], r["run"])
        self.assertTrue(r["synthetic"])
        self.assertFalse(r["production_approved"])
        self.assertEqual(len(r["engines"]), 10)
        self.assertEqual(len(metrics(r)), 19)
        self.assertEqual(sum(x["status"] == "Untested" for x in r["checks"]), 3)
        e = r["engines"]
        self.assertEqual(len(e["Agent evaluation"]["agents"]), 12)
        self.assertEqual(
            e["Clinical review"]["met"] + e["Clinical review"]["gaps"],
            e["Clinical review"]["eligible"],
        )
        self.assertEqual(e["Regulatory"]["accepted"], 2)
        self.assertEqual(e["Clearinghouse"]["blocked"], 100)
        self.assertEqual(e["Recovery"]["restored"], 100)
        self.assertEqual(e["Recovery"]["duplicate_posts"], 0)
        self.assertEqual(len(e["Healthcare market"]["plans"]), 100)
        self.assertEqual(
            sum(s["claims"] for s in e["Healthcare market"]["specialties"]), 60000
        )
        self.assertEqual(
            e["Payers"]["paid_cents"] + e["Payers"]["unpaid_cents"],
            e["Payers"]["allowed_cents"],
        )

    def test_missing_or_corrupted(self):
        e = copy.deepcopy(self.reference["engines"])
        e["Healthcare market"]["audit"][0]["hash"] = "changed"
        e["Payers"].update(tp=0, fp=0)
        e["Agent evaluation"]["changes"] = 1
        checks = metrics(dict(checks=lab.targets(e)))
        self.assertEqual(checks["Audit traceability"]["status"], "Fail")
        self.assertEqual(checks["Denial precision"]["status"], "Untested")
        self.assertEqual(checks["Unsupported coding changes"]["status"], "Fail")

    def test_incident(self):
        p = {
            **PRESETS["Payer disruption"],
            **PRESETS["Recovery delay"],
            **PRESETS["Evidence loss"],
            "paths": 100,
            "virtual_users": 20000,
        }
        r = lab.run(p)
        self.assertIn(r["engines"]["Clinical review"]["route"], ["hold", "claims"])
        self.assertEqual(sum(r["engines"]["Workload"]["mix"].values()), 20000)
        for name in [
            "Payment posting accuracy",
            "Financial reconciliation",
            "First-pass clean claims",
            "Recovery point",
            "Recovery time",
            "Missed filing deadlines",
            "Analytics availability",
            "Core availability",
        ]:
            self.assertEqual(metrics(r)[name]["status"], "Fail", name)

    def test_policy(self):
        adjusted = lab.run(dict(paths=100, correction_pct=100))
        self.assertEqual(adjusted["engines"]["Payers"]["preventable"], 0)
        self.assertGreater(adjusted["engines"]["Payers"]["corrected"], 0)

    def test_sales(self):
        p = parameters(
            dict(
                paths=100,
                customers=0,
                leads=10,
                win_bps=10000,
                churn_bps=0,
                slots=5,
                price=100000,
                months=2,
            )
        )
        r = commercial(p)
        self.assertEqual(r["first_month_if_hit"], [2] * 3)
        self.assertEqual(r["monthly"][-1]["waiting"], [10] * 3)
        self.assertEqual(r["monthly"][0]["mrr"], [500000] * 3)
        self.assertEqual(commercial(dict(p, slots=0))["ever_pct"], 0)

    def test_isolation_and_bounds(self):
        c = main.app.test_client()
        t = uuid.uuid4().hex
        with patch.object(
            main, "identity", return_value=(t, "admin", ["admin"])
        ) as auth:
            for bad in [
                dict(size="Enterprise"),
                dict(paths=10001),
                dict(churn_bps=True),
                dict(customers=-1),
                dict(tenant="x"),
                dict(patient="none"),
            ]:
                self.assertEqual(c.post("/simulation", json=bad).status_code, 422)
            s, rev = main.change(t, "admin")
            for _ in range(2):
                self.assertEqual(
                    c.post("/simulation", json={"paths": 100}).json["run"],
                    self.reference["run"],
                )
            self.assertEqual(len(c.get("/simulation").json["history"]), 1)
            self.assertEqual(main.change(t, "admin"), (s, rev))
            auth.return_value = (t, "reader", ["reader"])
            self.assertEqual(c.get("/simulation").status_code, 403)
            auth.return_value = (uuid.uuid4().hex, "admin", ["admin"])
            self.assertEqual(c.get("/simulation").json["history"], [])

    def test_strict_latency(self):
        trial = dict(
            event_ms=4999,
            dashboard5000=dict(p95_ms=2000, errors=0),
            predict50=dict(p95_ms=100, errors=1),
        )
        r = lab.run(dict(paths=100), [trial] * 3)
        self.assertEqual(metrics(r)["Dashboard p95"]["status"], "Fail")
        self.assertEqual(metrics(r)["Prediction p95"]["status"], "Fail")
        self.assertEqual(metrics(r)["Event processing"]["status"], "Pass")
