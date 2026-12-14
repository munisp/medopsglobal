import base64, datetime as dt, json, os, time, unittest, tempfile
from unittest.mock import patch, Mock
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature
from deploy.digitalocean import recovery, pair
import outreach, prospects, prospect_feed


def enc(v):
    return base64.b64encode(v).decode()


def public(k):
    return enc(k.public_key().public_bytes_raw())


class Commercial(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 12, 1)
        self.row = dict(
            company="Sample Rehabilitation",
            track="Practice",
            state="MD",
            locations=6,
            need=True,
            buyer=True,
            source="A1",
        )
        self.s = {}
        outreach.apply(
            self.s,
            "lead_import",
            dict(packet=json.dumps([self.row, self.row]), owner="sales"),
            "rep",
            self.t,
        )
        (self.lead,) = self.s["leads"]

    def act(self, action, actor="rep", **kw):
        outreach.apply(
            self.s,
            "lead_" + action,
            dict(id=self.lead["id"], ticket="T-1", due="2027-01-01", **kw),
            actor,
            self.t,
        )

    def test_conversion(self):
        self.assertEqual(self.lead["score"], 100)
        with self.assertRaises(ValueError):
            self.act("step", stage="Pilot")
        for stage in outreach.STAGES[1:4]:
            self.act("step", stage=stage)
        with self.assertRaises(ValueError):
            self.act("step", stage="Agreement")
        self.act("deal", monthly="2350.33", close="2026-12-30")
        self.assertEqual(self.lead["deal"]["monthly"], 235033)
        self.act("step", stage="Agreement")
        with self.assertRaises(ValueError):
            self.act("step", stage="Pilot")
        for k in outreach.CHECKS:
            self.act("check", step=k, expires="2026-12-15")
            with self.assertRaises(ValueError):
                self.act("verify", step=k)
            self.act("verify", "reviewer", step=k)
        self.act("step", stage="Pilot")
        self.t = dt.date(2026, 12, 15)
        with self.assertRaises(ValueError):
            self.act("step", stage="Evaluation")

    def test_stop(self):
        self.act("step", stage="Do not contact")
        with self.assertRaises(ValueError):
            self.act("demo")
        self.act(
            "import",
            packet=json.dumps(
                [dict(self.row, company="Sample-Rehabilitation", source="A2")]
            ),
            owner="rep",
        )
        self.assertEqual(len(self.s["leads"]), 1)
        self.assertFalse(outreach.dashboard(self.s, self.t)[0]["draft"])
        with self.assertRaises(ValueError):
            self.act(
                "import",
                packet=json.dumps([dict(self.row, email="private")]),
                owner="x",
            )

    def test_demo(self):
        demo = outreach.demo("Health plan")
        self.assertTrue(
            demo["synthetic"] and demo["sample_measures"] and not demo["release"]
        )

    def test_package(self):
        k = Ed25519PrivateKey.generate()
        row = {
            "Entity Type Code": "2",
            "NPI": "1234567890",
            "Provider Organization Name (Legal Business Name)": "Fixture PT",
            "Provider Business Practice Location Address State Name": "MD",
            "Healthcare Provider Taxonomy Code_1": "test",
            "phone": "excluded",
        }
        rows = list(
            prospects.organizations(
                [row, row, {**row, "Entity Type Code": "1", "NPI": "2345678901"}],
                {"MD"},
                {"test"},
            )
        )
        self.assertEqual(len(rows), 1)
        doc = prospect_feed.package(rows, "ops", "rep", 1, self.t, k)
        payload = base64.b64decode(doc["payload"])
        k.public_key().verify(base64.b64decode(doc["signature"]), payload)
        self.assertNotIn(b"phone", payload)
        self.assertEqual(json.loads(payload)["rows"], rows)

    def test_signed_batch(self):
        k = Ed25519PrivateKey.generate()
        d = dict(
            tenant="ops",
            kind="organization-feed-v1",
            sequence=1,
            issued=str(self.t),
            expires="2026-12-06",
            owner="rep",
            rows=[self.row],
        )
        raw = json.dumps(d).encode()
        with tempfile.TemporaryDirectory() as td, patch.dict(
            os.environ,
            MEDOPS_COMPANY_TENANT="ops",
            MEDOPS_PROSPECT_KEY=public(k),
            MEDOPS_PROSPECT_FEED=td + "/in",
        ):
            p = Path(td) / "in"
            p.write_text(json.dumps(dict(payload=enc(raw), signature=enc(k.sign(raw)))))
            s = {}
            self.assertFalse(outreach.intake(s, "other", self.t))
            self.assertTrue(outreach.intake(s, "ops", self.t))
            self.assertFalse(outreach.intake(s, "ops", self.t))
            p.write_text(
                json.dumps(dict(payload=enc(raw + b" "), signature=enc(k.sign(raw))))
            )
            with self.assertRaises(InvalidSignature):
                outreach.intake(s, "ops", self.t)

    def test_recovery(self):
        keys = {k: Ed25519PrivateKey.generate() for k in ("security", "operations")}
        scope = dict(
            tenant="demo",
            primary="nyc3",
            recovery="atl1",
            database="writer",
            replica="replica",
            replica_id="secondary",
        )
        policy = dict(scope=scope, **{k: public(v) for k, v in keys.items()})
        now = int(time.time())
        plan = dict(
            action="promote-postgres-v1",
            scope=scope,
            observed=now,
            expires=now + 250,
            lag_seconds=5,
            writer_fenced_sha256="a" * 64,
            restore_drill_sha256="b" * 64,
        )

        def sign(p):
            raw = json.dumps(p, sort_keys=True, separators=(",", ":")).encode()
            return dict(
                plan=p, signatures={k: enc(v.sign(raw)) for k, v in keys.items()}
            )

        e = sign(plan)
        for bad in (
            dict(expires=now),
            dict(lag_seconds=301),
            dict(scope=dict(scope, recovery="other")),
        ):
            with self.assertRaises(ValueError):
                recovery.execute(sign(dict(plan, **bad)), policy)
        with self.assertRaises(ValueError):
            recovery.execute(e, dict(policy, operations=policy["security"]))
        run = Mock(
            return_value=json.dumps(
                dict(id="secondary", region="atl1", name="replica", status="online")
            )
        )
        recovery.execute(e, policy, run=run)
        run.assert_not_called()
        with tempfile.TemporaryDirectory() as td:
            recovery.execute(e, policy, Path(td), run)
            with self.assertRaises(FileExistsError):
                recovery.execute(e, policy, Path(td), run)
            self.assertEqual(sum(c.args[0] == "promote" for c in run.call_args_list), 1)

    def test_standby(self):
        with patch.object(
            pair,
            "cluster",
            side_effect=[dict(spec=dict(replicas=0), status={}), dict(items=[{}])],
        ):
            with self.assertRaises(ValueError):
                pair.monitor({}, "demo", "iq", 0, "digest")
