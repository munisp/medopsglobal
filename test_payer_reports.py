import copy, datetime as dt, json, os, sqlite3, tempfile, unittest
from unittest.mock import patch
import payer_iq, payer_study
import test_payer_iq as fixture


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, MODE="demo", OIDC_ISSUER="")
        env.start()
        self.addCleanup(env.stop)
        self.db = tmp.name + "/db"
        self.c = payer_iq.create_app(demo_db=self.db).test_client()
        self.s = self.post("sponsor", action="open")
        self.act("director", "approve")
        for role in ("reader1", "reader2"):
            for i in range(1, 13):
                self.act(role, "read", member="M" + str(i), label="Met")
        self.request = dict(
            id=self.s["id"], revision=self.s["revision"], operation="issue"
        )

    def post(self, role, **body):
        r = self.c.post("/studies", json=body, headers={"X-Demo-Role": role})
        self.assertEqual(r.status_code, 200)
        return r.json

    def act(self, role, action, **kwargs):
        self.s = self.post(
            role,
            action=action,
            id=self.s["id"],
            revision=self.s["revision"],
            ticket="T",
            **kwargs
        )

    def test_revoke_and_replay(self):
        self.assertNotIn("report", self.c.get("/studies").json["studies"][0])
        doc = self.c.post("/reports", json=self.request).json
        self.assertFalse(doc["production_approved"])
        verify = dict(self.request, operation="verify", document=doc)
        self.assertEqual(self.c.post("/reports", json=verify).status_code, 200)
        fake = copy.deepcopy(verify)
        fake["document"]["production_approved"] = True
        self.assertEqual(self.c.post("/reports", json=fake).status_code, 403)
        self.assertEqual(
            self.c.post(
                "/reports", json=self.request, headers={"X-Demo-Role": "reader2"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.c.post("/reports", json=dict(self.request, revision=1)).status_code,
            409,
        )
        self.act("director", "stop")
        for view in (self.s, self.c.get("/studies").json["studies"][0]):
            for k in ("report", "metrics", "distribution", "queue", "can_export"):
                self.assertNotIn(k, view)
        for p in (
            verify,
            self.request,
            dict(self.request, revision=self.s["revision"]),
        ):
            self.assertEqual(self.c.post("/reports", json=p).status_code, 403)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(
                dict(
                    db.execute(
                        "SELECT decision,count(*) FROM iq_report_events GROUP BY decision"
                    )
                ),
                {"allowed": 2, "denied": 6},
            )

    def test_mobile(self):
        card = self.c.get("/mobile/iq").json["studies"][0]
        self.assertEqual(card["cases"], 12)
        self.assertNotIn("M1", str(card))
        self.act("director", "stop")
        self.assertEqual(
            set(self.c.get("/mobile/iq").json["studies"][0]),
            {"product", "year", "phase"},
        )

    def test_corrupt_trail_blocks_export(self):
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM iq_trail WHERE rev=2")
        self.assertEqual(self.c.post("/reports", json=self.request).status_code, 403)

    def test_corrupt_state_rejected_before_read_or_update(self):
        with sqlite3.connect(self.db) as db:
            study = json.loads(db.execute("select body from iq_studies").fetchone()[0])
            study["metrics"]["cases"] = 99999
            db.execute("update iq_studies set body=?", (json.dumps(study),))
        for path in ("/studies", "/mobile/iq"):
            self.assertEqual(self.c.get(path).status_code, 422)
        self.assertEqual(
            self.c.post(
                "/studies",
                headers={"X-Demo-Role": "director"},
                json=dict(self.request, action="stop", ticket="hold"),
            ).status_code,
            422,
        )

    def test_real_classification_withdrawal(self):
        p = fixture.Protocol("test_packet_binding")
        p.setUp()
        self.addCleanup(p.doCleanups)
        p.review()
        p.act("resolve", "adjudicator", member="M1", label="Met", ticket="r")
        p.act("accept", "director", ticket="A")

        def view():
            return payer_study.view(p.s, "sponsor", "sponsor", p.day)

        self.assertTrue(view()["can_export"])
        p.milestone("permitted_use", 2, "withdrawn")
        self.assertEqual(view()["phase"], "Program hold")
        for k in ("metrics", "report", "can_export", "distribution"):
            self.assertNotIn(k, view())
