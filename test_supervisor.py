import base64, json, os, sqlite3, time, unittest, uuid
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_app import main, sample
import autonomy as a, reliability as rel
from checks.measure_slo import probe, compile_window


def b64(raw):
    return base64.b64encode(raw).decode()


class Supervisor(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        self.t = uuid.uuid4().hex
        self.now = int(time.time()) // 60 * 60
        self.today = str(main.today())
        self.s = dict(items=[])
        env = patch.dict(
            os.environ,
            AUTOMATION_TENANT=self.t,
            MEDOPS_SLO_AUTHORITY=b64(self.key.public_key().public_bytes_raw()),
            PUBLIC_URL="https://example.invalid",
            IMAGE="app@sha256:" + "a" * 64,
            PAYER_URL="https://partner.invalid",
            PAYER_ENABLED="yes",
            PAYER_TENANT=self.t,
            PAYER_TOKEN="fixture",
            MEDOPS_STATUS="enabled",
        )
        env.start()
        self.addCleanup(env.stop)
        self.d = dict(
            tenant=self.t,
            phase="shadow",
            target=os.environ["PUBLIC_URL"],
            route=rel.route(),
            image=os.environ["IMAGE"],
            source_digest="a" * 64,
            complete=True,
            verified_restore=True,
            financial_reconciled=True,
            kind="production",
            unavailable_seconds=1296,
            transactions=1000,
            incorrect=1,
            tp=95,
            fp=10,
            fn=5,
            rpo=300,
            rto=1800,
            **dict.fromkeys(rel.ZERO, 0)
        )

    def packet(self, **change):
        raw = json.dumps(
            dict(dict(self.d, end=self.now, restore_at=self.now - 60), **change)
        ).encode()
        return json.dumps(dict(payload=b64(raw), signature=b64(self.key.sign(raw))))

    def op(self, q, action, actor="admin", mode="supervised", **change):
        p = dict(ticket="CR1", mode=mode, packet=self.packet(**change))
        a.apply(q, self.t, self.s, action, p, actor, self.today, self.now)

    def test_thresholds(self):
        d = rel.decode(self.packet(), self.t, self.now)

        def failing(**changes):
            return {
                c["key"]
                for c in rel.evaluate(dict(d, **changes))
                if c["status"] != "Pass"
            }

        self.assertFalse(failing())
        self.assertEqual(
            failing(
                incorrect=2,
                unavailable_seconds=1297,
                rpo=301,
                rto=1801,
                fn=6,
                fp=11,
                **dict.fromkeys(rel.ZERO, 1)
            ),
            set(rel.TARGETS),
        )
        self.assertEqual(failing(tp=0, fn=0, fp=0), {"precision", "recall"})

    def test_binding(self):
        for packet in [
            self.packet(target="other"),
            self.packet(image="other"),
            self.packet(route="other"),
            self.packet(tenant="other"),
            self.packet(incorrect=True),
            self.packet(end=self.now + 1),
            self.packet()[:-5],
        ]:
            with self.assertRaises(ValueError):
                rel.decode(packet, self.t, self.now)
        with self.assertRaises(ValueError):
            rel.decode(self.packet(), self.t, self.now + rel.DAY)

    def test_evidence_holds(self):
        with main.db() as q:
            for fields in [
                dict(kind="exercise"),
                dict(complete=False),
                dict(verified_restore=False),
                dict(financial_reconciled=False),
                dict(transactions=999),
                dict(phase="supervised"),
            ]:
                self.now += 60
                self.op(q, "slo_import", **fields)
                with self.assertRaises(ValueError):
                    self.op(q, "mode_request")
                with self.assertRaises(ValueError):
                    self.op(q, "slo_import")

    @patch("edi_release.verify")
    def test_promotion_rollback(self, permit):
        with main.db() as q:
            self.op(q, "slo_import")
            with self.assertRaises(ValueError):
                self.op(q, "mode_request", mode="exception")
            self.op(q, "mode_request")
            with self.assertRaises(ValueError):
                self.op(q, "mode_approve")
            self.op(q, "mode_approve", "reviewer")
            for i in range(60):
                self.now += 43200
                self.op(q, "slo_import", phase="mixed" if i < 59 else "supervised")
                if not i:
                    with self.assertRaises(ValueError):
                        self.op(q, "mode_request", mode="exception")
            self.op(q, "mode_request", mode="exception")
            self.op(q, "mode_approve", "reviewer", "exception")
            self.assertEqual(
                a.status(q, self.t, self.s, self.today, self.now)["effective"],
                "exception",
            )
            q(
                "INSERT INTO edi_files(tenant,id,state) VALUES(?,?,'queued')",
                (self.t, "f"),
            )
            self.s["items"].append(dict(state="Filed", follow=dict(auto=True)))
            self.now += 60
            self.op(q, "slo_import", phase="exception", duplicates=1)
            self.assertEqual(a.read(self.s)["mode"], "shadow")
            self.assertFalse(self.s["items"][0]["follow"]["auto"])
            self.assertEqual(
                q("SELECT state FROM edi_files WHERE tenant=?", (self.t,)).fetchone()[
                    0
                ],
                "pending",
            )

    @patch("edi_release.verify")
    def test_gap(self, permit):
        with main.db() as q:
            self.op(q, "slo_import")
            self.op(q, "mode_request")
            self.op(q, "mode_approve", "reviewer")
            self.now += rel.DAY
            self.assertEqual(
                a.status(q, self.t, self.s, self.today, self.now)["effective"], "shadow"
            )
            self.op(q, "slo_import", phase="supervised")
            self.assertEqual(a.read(self.s)["mode"], "shadow")

    @patch("main.issuer", "deployed")
    @patch("edi_release.verify")
    def test_queue(self, permit):
        def change(op, p, actor="admin"):
            return main.change(self.t, actor, op, p)[0]

        r = change(*sample())["items"][0]
        params = dict(id=r["id"], check="Authorized", reference="ref")
        with self.assertRaises(ValueError):
            change("inquiry", params)
        change("slo_import", dict(packet=self.packet()))
        p = dict(mode="supervised", ticket="CR")
        change("mode_request", p)
        change("mode_approve", p, "other")
        s = change("inquiry", params)
        self.assertEqual(s["items"][0]["requests"][-1]["state"], "queued")
        with main.db() as q, self.assertRaises(ValueError):
            a.require_send(q, self.t, s, self.today, True)
        s = change("mode_restrict", p)
        self.assertEqual(s["items"][0]["requests"][-1]["state"], "cancelled")
        with main.db() as q, self.assertRaises(ValueError):
            a.edi_gate(q, self.t)

    @patch("main.issuer", "deployed")
    @patch.dict(os.environ, REQUIRE_PAYMENT="0")
    def test_api_permissions(self):
        client = main.app.test_client()
        for roles, action in [
            (["operator"], "mode_request"),
            (["admin"], "mode_approve"),
            (["reader"], "slo_import"),
        ]:
            with patch("main.identity", return_value=(self.t, "requester", roles)):
                result = client.post(
                    "/api",
                    json={"action": action, "fields": {}, "rev": 0},
                    headers={"Idempotency-Key": "fixture"},
                )
                self.assertEqual(result.status_code, 403)

    @patch("edi_release.verify")
    def test_permit_and_incident(self, permit):
        with main.db() as q:
            self.op(q, "slo_import")
            self.op(q, "mode_request")
            self.op(q, "mode_approve", "reviewer")
            permit.side_effect = ValueError("expired")
            self.assertTrue(a.assess(q, self.t, self.s, self.today, self.now))
            self.assertEqual(a.read(self.s)["mode"], "shadow")
            with self.assertRaises(ValueError):
                self.op(q, "mode_request")

    @patch("checks.measure_slo.requests.get")
    def test_probe(self, get):
        target = self.d["target"]
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        r = get.return_value.__enter__.return_value
        r.status_code = 200
        r.json.return_value = {"ok": True}
        stamp = self.now - 60
        self.assertTrue(probe(db, target, stamp))
        r.status_code = 503
        self.assertFalse(probe(db, target, stamp + 3))
        r.status_code = 200
        probe(db, target, stamp + 4)
        db.executemany(
            "INSERT INTO observations VALUES(?,?,1)",
            ((target, k) for k in range(self.now - rel.WINDOW + 60, stamp, 60)),
        )
        m = dict(
            self.d,
            end=self.now,
            restore=dict(
                last_recovered=stamp - 30, incident=stamp, operational=self.now
            ),
        )
        row = dict(id="1", tenant=self.t, phase="shadow", at=stamp)
        tx = dict(row, incorrect="0", **dict.fromkeys(rel.ZERO, "0"))
        prediction = dict(row, denied="1", score="70", forecast_at=stamp - 1)
        doc = compile_window(db, target, m, [tx], [prediction])
        self.assertEqual(
            (doc["unavailable_seconds"], doc["rpo"], doc["rto"], doc["tp"]),
            (120, 30, 60, 1),
        )
        with self.assertRaises(ValueError):
            compile_window(db, target, m, [tx, tx], [])
        with self.assertRaises(ValueError):
            compile_window(db, target, m, [], [dict(prediction, forecast_at=stamp)])
