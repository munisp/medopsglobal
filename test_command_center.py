import unittest, uuid
from unittest.mock import patch
from test_app import main, sample
import command_center as cc, analytic_lab as lab, adaptive


class Command(unittest.TestCase):
    def setUp(self):
        self.t = uuid.uuid4().hex
        auth = patch.object(
            main, "identity", return_value=(self.t, "tester", ["admin"])
        )
        self.auth = auth.start()
        self.addCleanup(auth.stop)
        self.c = main.app.test_client()
        self.case = self.c.get("/api").json["rows"][0]["id"]
        self.snap = self.c.get("/command").json

    def post(self, action, **kwargs):
        return self.c.post(
            "/command", json=dict(run=self.snap["run"], action=action, **kwargs)
        )

    def test_negotiation(self):
        import gzip, json

        headers = {"Accept-Encoding": "gzip"}
        r = self.c.get("/command", headers=headers)
        self.assertEqual(r.headers["Content-Encoding"], "gzip")
        self.assertEqual(json.loads(gzip.decompress(r.data)), self.snap)
        plain = self.c.get(
            "/command", headers={"Accept-Encoding": "gzip;q=0, identity"}
        )
        self.assertNotIn("Content-Encoding", plain.headers)
        self.assertEqual(plain.json, self.snap)
        self.auth.return_value = (self.t, "tester", ["reader"])
        self.assertEqual(self.c.get("/command", headers=headers).status_code, 403)

    def test_workspace(self):
        self.assertEqual(len(self.snap["agents"]), 12)
        self.assertTrue(self.snap["synthetic"])
        self.assertEqual(
            self.post("ask", question="How is access?").json["agent"], "Geospatial"
        )
        self.assertEqual(self.post("ask", question="delete").status_code, 422)
        self.assertEqual(len(self.post("predict", id=self.case).json["log_odds"]), 5)
        self.auth.return_value = (self.t, "tester", ["reader"])
        self.assertEqual(self.c.get("/command").status_code, 403)
        self.auth.return_value = (uuid.uuid4().hex, "tester", ["admin"])
        self.assertEqual(self.post("predict", id=self.case).status_code, 409)

    def test_decision_and_stale_view(self):
        p = dict(agent="Contract intelligence", decision="Escalated", reference="QA")
        self.assertEqual(self.post("review", **p).status_code, 200)
        self.assertEqual(self.post("review", **p).status_code, 409)
        self.assertIn(p["agent"], self.c.get("/command").json["decisions"])
        op, fields = sample()
        main.change(self.t, "tester", op, fields, 0, "new")
        self.assertEqual(self.post("simulate", changes={}).status_code, 409)

    def test_simulation(self):
        x = self.post("simulate", changes={"staff": 0}, rate=5).json
        self.assertEqual(x, self.post("simulate", changes={"staff": 0}, rate=5).json)
        self.assertEqual(x["scenario"]["processed"], [0] * 3)
        self.assertGreater(x["scenario"]["backlog"][1], 450)
        self.assertEqual(self.post("simulate", changes={"staff": -1}).status_code, 422)
        self.assertEqual(main.change(self.t, "tester")[1], self.snap["revision"])

    def test_projection(self):
        main.change(self.t, "tester", "pi_demo", dict(ticket="qa"), 0, "import")
        # Pick this job even if other tests share the same fixture database.
        with main.db() as q:
            q("UPDATE analytical_jobs SET queued=0 WHERE tenant=?", (self.t,))
        cc.drain(main.db, main.change, main.products_for, main.today(), False)
        with main.db() as q:
            self.assertFalse(
                q("SELECT 1 FROM analytical_jobs WHERE tenant=?", (self.t,)).fetchone()
            )
            self.assertEqual(
                q(
                    "SELECT COUNT(*) FROM analytical_audit WHERE tenant=?", (self.t,)
                ).fetchone()[0],
                24,
            )
            self.assertEqual(
                q(
                    "SELECT rev FROM analytical_views WHERE tenant=?", (self.t,)
                ).fetchone()[0],
                1,
            )
            self.assertTrue(
                q(
                    "SELECT 1 FROM analytical_models WHERE tenant=?", (self.t,)
                ).fetchone()
            )

    def test_current_workspace(self):
        with patch.object(
            cc,
            "settings",
            return_value=dict(twin=cc.fixture()["twin"], use_workspace_backlog=True),
        ):
            self.snap = self.c.get("/command").json
            self.assertLess(self.snap["twin"]["backlog"], 450)
            self.assertEqual(self.post("predict", id=self.case).status_code, 409)


class Methods(unittest.TestCase):
    def test_validation(self):
        data = cc.fixture()
        self.assertGreater(lab.impact(data["impact"])["lower"], 0)
        a = lab.access(data["access"])
        self.assertEqual(a["served"] + a["unserved"], 195)
        self.assertEqual(a["served"] + a["available"], 85)
        w = [0.0] * 5
        rows = [
            dict(confirmed=i % 2 == 1, paid=0, amount=100, reason="Eligibility")
            for i in range(60)
        ]
        updates = [lab.local(rows, w, s) for s in "abc"]
        self.assertEqual(lab.aggregate(updates, w)["rows"], 180)
        with self.assertRaises(ValueError):
            lab.aggregate(updates + [updates[0]], w)
        with self.assertRaises(ValueError):
            lab.aggregate(updates, [1.0] * 5)

    def test_guard(self):
        m = dict(support_density=1)
        v = dict(brier=0.1, baseline_brier=0.2)
        c = {"a": dict(signals=[])}
        self.assertEqual(adaptive.monitor(m, v, c)["mode"], "hold")
        v["claims_only"] = dict(v, pairs=120)
        self.assertEqual(adaptive.monitor(m, v, c)["mode"], "claims")
        c["a"]["signals"].append(dict(direction="support"))
        self.assertEqual(adaptive.monitor(m, v, c)["mode"], "graph")

    def test_allocation(self):
        rows = [
            dict(
                member=k,
                kind="Integrity" if k == "a" else "Discovery",
                probability=0.9,
                cost=n,
            )
            for k, n in zip("abc", [30, 45, 10])
        ]
        policy = dict(conflict_minimum=1, cost_cents=40, discovery_percent=75)
        self.assertEqual(adaptive.optimize(rows, 2, policy), ["a", "c"])
        with self.assertRaises(ValueError):
            adaptive.optimize(rows, 2, dict(policy, cost_cents=29))
