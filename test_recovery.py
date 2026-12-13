import datetime as dt, json, os, uuid, unittest, time
from unittest.mock import patch, Mock
import requests
from test_app import main
import domain, payer, stream, integrations, remittance

edi = "ST*835*101~BPR*I*100*C*ACH~TRN*1*ABC123*ORIGIN~CLP*PT-100*1*200*100~SE*5*101~"


class Recovery(unittest.TestCase):
    def setUp(self):
        self.t = uuid.uuid4().hex
        s, _ = main.change(self.t, "author")
        self.id = s["items"][0]["id"]
        env = patch.dict(
            os.environ,
            PAYER_ENABLED="yes",
            PAYER_URL="https://example.invalid",
            PAYER_TOKEN="fixture",
            PAYER_TENANT=self.t,
        )
        env.start()
        self.addCleanup(env.stop)

    def act(self, a=None, who="admin", **fields):
        s, _ = main.change(self.t, who, a, dict(id=self.id, **fields))
        return s["items"][0]

    def test_journal(self):
        with patch.dict(os.environ, TB_ADDRESSES="fixture"):
            self.act("remit", "import", edi=edi)
            with patch.object(main, "issuer", "fixture"), self.assertRaises(
                Exception
            ) as err:
                self.act("allocate", "import", trace="ABC123", check="Verified")
            self.assertEqual(err.exception.code, 403)
            r = self.act("allocate", trace="ABC123", check="Verified")
            self.assertEqual(r["paid"], 10000)
            ref = r["receipts"][0]
            self.act("remit", edi=edi)
            with self.assertRaises(ValueError):
                self.act("allocate", trace="ABC123", check="Verified")
            r = self.act("reverse", "manager", ref=ref, reason="returned")
            self.assertFalse(r["paid"])
            with self.assertRaises(ValueError):
                self.act("reverse", "manager", ref=ref, reason="retry")
            with main.db() as q:
                self.assertEqual(
                    set(
                        q(
                            "SELECT debit,credit,cents FROM journals WHERE tenant=?",
                            (self.t,),
                        ).fetchall()
                    ),
                    {
                        ("RecoveryClearing", "ClaimReceivables", 10000),
                        ("ClaimReceivables", "RecoveryClearing", 10000),
                    },
                )
                self.assertEqual(
                    q(
                        "SELECT count(*) FROM fanout WHERE tenant=? AND dest='tigerbeetle'",
                        (self.t,),
                    ).fetchone()[0],
                    2,
                )

    def test_manual_hold(self):
        for raw in (
            edi.replace("I*100", "I*101"),
            edi.replace("SE*5*101", "SE*6*101"),
            edi.replace("100*1*", "100*22*"),
            edi.replace("SE*5", "PLB*1~SE*6"),
        ):
            self.act("remit", edi=raw)
            with self.assertRaises(ValueError):
                self.act("allocate", trace="ABC123", check="Verified")
        with self.assertRaises(ValueError):
            self.act("remit", edi=edi.replace("200*100", "200*bad"))

    def test_dispatch(self):
        self.act("prepare", "author", proof="private")
        self.act("approve")
        r = self.act("dispatch", check="Authorized", reference="external")
        key = r["requests"][0]["id"]
        with self.assertRaises(ValueError):
            self.act("payment", amount="10", ref="C1")
        with patch("payer.requests.post", side_effect=requests.Timeout()) as post:
            payer.work(main.db, main.change, False)
            self.assertEqual(post.call_args.kwargs["headers"]["Idempotency-Key"], key)
            self.assertEqual(self.act()["state"], "Approved")
            later = time.time() + 400
            response = Mock(status_code=200)
            response.json.return_value = dict(
                id=key, kind="appeal", state="accepted", receipt="G1"
            )
            with patch("payer.requests.get", return_value=response), patch(
                "time.time", return_value=later
            ):
                payer.work(main.db, main.change, False)
            self.assertEqual(post.call_count, 1)
            self.assertEqual(self.act()["confirmation"], "G1")
            self.assertEqual(self.act()["state"], "Filed")

    def test_eligibility(self):
        r = self.act("inquiry", check="Authorized", reference="partner-1")
        response = Mock(status_code=200)
        response.json.return_value = dict(
            id=r["requests"][-1]["id"],
            kind="eligibility",
            state="inactive",
            receipt="X2",
        )
        with patch("payer.requests.post", return_value=response) as post:
            payer.work(main.db, main.change, False)
            self.assertNotIn("evidence", post.call_args.kwargs["json"])
        r = self.act()
        self.assertEqual(r["state"], "Investigate")
        self.assertEqual(r["requests"][0]["state"], "inactive")
        self.assertFalse(payer.configured("other"))

    def test_destination(self):
        self.act("inquiry", check="Authorized", reference="partner-1")
        with patch.dict(os.environ, PAYER_URL="https://alternate.invalid"), patch(
            "payer.requests.post"
        ) as post:
            payer.work(main.db, main.change, False)
            post.assert_not_called()
        self.assertEqual(self.act()["requests"][-1]["state"], "queued")

    def test_cancel(self):
        self.act("inquiry", check="Authorized", reference="partner-1")
        self.act("cancel")
        with patch("payer.requests.post") as post:
            payer.work(main.db, main.change, False)
            post.assert_not_called()

    def test_consumer(self):
        self.act("prepare", proof="private")
        with main.db() as q:
            raw = q("SELECT body FROM events WHERE tenant=?", (self.t,)).fetchone()[0]
        data = integrations.projection(self.t, raw)
        msg = Mock()
        msg.key.return_value = data["workspace"].encode()
        msg.value.return_value = json.dumps(data).encode()
        msg.partition.return_value = 1
        msg.offset.return_value = 42
        self.assertTrue(stream.record(main.db, msg))
        self.assertTrue(stream.record(main.db, msg))
        msg.value.return_value = json.dumps(dict(data, actor="wrong")).encode()
        self.assertFalse(stream.record(main.db, msg))
        with main.db() as q:
            self.assertEqual(stream.activity(q, self.t)[0]["count"], 1)

    def test_expired(self):
        self.act("prepare", proof="approval")
        self.act("approve")
        with patch.object(
            main, "today", return_value=main.today() + dt.timedelta(days=5)
        ), self.assertRaises(ValueError):
            self.act("file", confirmation="x")

    def test_stalled(self):
        self.act("prepare", "author", proof="evidence")
        self.act("approve")
        r = self.act("dispatch", check="Authorized", reference="case")
        key = r["requests"][-1]["id"]
        self.act("payer_start", action="start", request=key)
        for _ in range(12):
            self.act("payer_result", action="result", request=key, result="pending")
        data = dict(
            request=key,
            result="accepted",
            ticket="T1",
            check="Verified",
            receipt="receipt1",
        )
        with self.assertRaises(ValueError):
            self.act("resolve", **data)
        with self.assertRaises(ValueError):
            self.act("resolve", "manager", **dict(data, request="wrong"))
        self.assertEqual(self.act("resolve", "manager", **data)["state"], "Filed")
        with self.assertRaises(ValueError):
            self.act("resolve", "manager", **data)

    def test_command_replay(self):
        p = dict(id=self.id, amount="50", ref="receipt")
        main.change(self.t, "owner", "payment", p, 0, "stable")
        self.assertEqual(main.change(self.t, "owner", "payment", p, 0, "stable")[1], 1)
        with self.assertRaises(ValueError):
            main.change(
                self.t, "owner", "payment", dict(p, ref="different"), 1, "stable"
            )
        with self.assertRaises(ValueError):
            main.change(self.t, "other", "payment", p, 1, "stable")
        self.assertEqual(self.act()["paid"], 5000)
