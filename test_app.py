import unittest, tempfile, os, datetime as dt

folder = tempfile.TemporaryDirectory()
os.environ["DB"] = folder.name + "/test.db"
for k in [
    "MODEL_PROTOCOL",
    "OPS_WEBHOOK",
    "OPS_SIGNING_KEY",
    "SAM_API_KEY",
    "DATABASE_URL",
    "MODE",
    "OIDC_ISSUER",
    "STRIPE_KEY",
    "STRIPE_WEBHOOK",
    "MODEL_URL",
    "REQUIRE_PAYMENT",
    "KAFKA",
]:
    os.environ.pop(k, None)
import main, domain as d
from integrations import payment_intent


class API(unittest.TestCase):
    def test_dashboard(self):
        c = main.app.test_client()
        with c.get("/") as response:
            self.assertEqual(response.status_code, 200)
        self.assertTrue(c.get("/api").json["rows"])
        self.assertEqual(c.post("/api", json={}).status_code, 400)

    def test_isolation_revision_duplicate(self):
        a, _ = main.change("aa", "me")
        b, _ = main.change("bb", "me")
        self.assertNotEqual(a["items"][0]["id"], b["items"][0]["id"])
        action, p = sample()
        _, n = main.change("aa", "me", action, p, 0, "x")
        self.assertEqual(main.change("aa", "me", action, p, 0, "x")[1], n)
        with self.assertRaises(ValueError):
            main.change("aa", "me", action, p, 0, "y")

    def test_payment_format(self):
        self.assertEqual(payment_intent("a", {}, {}, 101)["amount"], "1.01")
        with self.assertRaises(ValueError):
            payment_intent("b", {}, {}, -1)


class Workflow(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 1, 1)
        self.s = d.seed(self.t)
        self.r = self.s["items"][0]

    def act(self, a, **p):
        d.apply(self.s, a, {"id": self.r["id"], **p}, self.t)

    def test_cycle(self):
        self.act("prepare", proof="auth")
        self.act("approve")
        self.act("file", confirmation="P1")
        self.act("payment", amount="200", ref="a")
        with self.assertRaises(ValueError):
            self.act("payment", amount="200", ref="a")
        with self.assertRaises(ValueError):
            self.act("payment", amount="4001", ref="b")
        self.act("payment", amount="4000", ref="b")
        self.assertEqual(self.r["state"], "Closed")

    def test_late(self):
        self.act("prepare", proof="late")
        self.t += dt.timedelta(days=5)
        with self.assertRaises(ValueError):
            self.act("approve")

    def test_classifier(self):
        self.act("triage", note="prior authorization expired")
        self.assertIn("Authorization", self.r["suggestion"])
        self.act("confirm", reason="Authorization")

    def test_eob(self):
        _, p = sample()
        p["resource"] = (
            '{"resourceType":"ExplanationOfBenefit","status":"active","id":"E1","insurer":{"display":"Demo"}}'
        )
        self.act("fhir", **p)
        self.assertEqual(self.s["items"][-1]["name"], "E1")


def sample():
    return "new", dict(
        name="sample",
        payer="a",
        amount="3",
        reason="Eligibility",
        owner="o",
        due="2030-01-01",
    )
