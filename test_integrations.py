import unittest, os, sqlite3, json, importlib.util
from contextlib import contextmanager
from unittest.mock import Mock, patch
from types import SimpleNamespace
import integrations as b, ledger_bridge as ledger


class Bridge(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.addCleanup(self.c.close)
        env = patch.dict(os.environ, dict(KAFKA="demo", REDIS_URL="demo"), clear=True)
        env.start()
        self.addCleanup(env.stop)
        with self.db() as q:
            q(
                "create table events(id text,tenant text,rev integer,sent integer,body text)"
            )
            q(
                "create table journals(id text,tenant text,debit text,credit text,cents integer)"
            )
            b.init(q)
        self.sinks = Mock()

    @contextmanager
    def db(self):
        with self.c:
            yield self.c.execute

    def event(self, q, n):
        e = dict(
            id=str(n), action="new", at="now", rev=n, member="private", actor="hidden"
        )
        q("insert into events values(?,'t',?,0,?)", (str(n), n, json.dumps(e)))
        b.stage(q, "t", str(n), n)

    def test_review_permissions(self):
        from test_app import main

        client = main.app.test_client()
        with patch.object(main, "identity", return_value=("t", "u", ["reader"])):
            self.assertEqual(client.get("/integration-status").status_code, 403)
        with patch.object(main, "issuer", "test"), patch.object(
            main, "identity", return_value=("t", "u", ["admin"])
        ):
            self.assertEqual(
                client.post("/integration-retry", json={}).status_code, 403
            )
        with patch.object(main, "issuer", "test"), patch.object(
            main, "identity", return_value=("t", "u", ["admin", "operations_reviewer"])
        ), patch.object(main, "db", self.db):
            self.assertEqual(
                client.post("/integration-retry", json={}).status_code, 400
            )
            with self.db() as q:
                self.event(q, 1)
                q("update fanout set state='review' where dest='redis'")
            payload = dict(destination="redis", source="1", ticket="incident-42")
            self.assertEqual(
                client.post("/integration-retry", json=payload).status_code, 200
            )
            self.assertEqual(
                client.post("/integration-retry", json=payload).status_code, 409
            )

    def test_backfill_pages(self):
        self.c.executemany(
            "insert into events values(?,'t',?,0,'{}')",
            [(str(i), i) for i in range(501)],
        )
        b.backfill(self.db)
        b.backfill(self.db)
        self.assertEqual(
            self.c.execute("select count(*) from fanout").fetchone()[0], 1002
        )

    def test_rollback(self):
        with self.assertRaises(ValueError), self.db() as q:
            self.event(q, 1)
            raise ValueError()
        for table in ("fanout", "events"):
            self.assertEqual(
                self.c.execute("select count(*) from " + table).fetchone()[0], 0
            )

    def test_isolated_recovery(self):
        with self.db() as q:
            self.event(q, 1)
            self.event(q, 2)
            b.stage(q, "t", "1", 1)
            q("update fanout set tries=7 where dest='redis' and seq=1")
        self.sinks.send.side_effect = TimeoutError
        with self.assertLogs(level="WARNING"):
            self.assertEqual(b.deliver(self.db, None, "redis", self.sinks), 0)
        self.sinks.send.side_effect = None
        self.assertEqual(b.deliver(self.db, None, "kafka", self.sinks), 2)
        self.assertEqual(b.deliver(self.db, None, "redis", self.sinks), 0)
        with self.db() as q:
            self.assertEqual(b.status(q, "t")["exceptions"][0]["attempts"], 8)
            self.assertFalse(b.retry(q, "other", "redis", "1", "ops", "case-2"))
            self.assertTrue(b.retry(q, "t", "redis", "1", "ops", "case-2"))
            self.assertFalse(b.retry(q, "t", "redis", "1", "ops", "case-2"))
            self.assertEqual(
                q("select actor,ticket from fanout_retries").fetchall(),
                [("ops", "case-2")],
            )
            self.assertEqual(q("select sum(sent) from events").fetchone()[0], 0)
        self.assertEqual(b.deliver(self.db, None, "redis", self.sinks), 2)
        self.assertEqual(
            self.c.execute("select sum(sent) from events").fetchone()[0], 2
        )
        sent = [x.args[1] for x in self.sinks.send.call_args_list]
        self.assertEqual([x["rev"] for x in sent], [1, 1, 2, 1, 2])
        self.assertEqual(set(sent[0]), {"id", "at", "rev", "action", "workspace"})

    def test_lease_recovery(self):
        with self.db() as q:
            self.event(q, 1)
        a = b.claim(self.db, None, "redis")
        self.assertIsNone(b.claim(self.db, None, "redis"))
        self.c.execute("update fanout set due=0")
        self.assertNotEqual(a[3], b.claim(self.db, None, "redis")[3])

    def test_dapr_and_journal(self):
        os.environ.update(DAPR_PORT="3500", TB_ADDRESSES="3000")
        with self.db() as q:
            self.event(q, 1)
            b.stage(q, "t", "j", 0, True)
            self.assertEqual(
                sorted(q("select dest,source from fanout").fetchall()),
                [("dapr", "1"), ("redis", "1"), ("tigerbeetle", "j")],
            )

    @unittest.skipUnless(importlib.util.find_spec("tigerbeetle"), "optional SDK")
    def test_ledger(self):
        import tigerbeetle as tb

        os.environ.update(TB_LEDGER="101", TB_CREATE_ACCOUNTS="yes")
        row = ("t", "ref", "Processor", "Subscriptions", 1400)
        accounts, x = ledger.build(row)
        client = Mock()
        client.create_accounts.return_value = [
            SimpleNamespace(status=tb.CreateAccountStatus.EXISTS)
        ] * 2
        client.create_transfers.return_value = [
            SimpleNamespace(status=tb.CreateTransferStatus.EXISTS)
        ]
        client.lookup_accounts.return_value = accounts
        client.lookup_transfers.return_value = [x]
        self.assertEqual(ledger.verify(client, row), str(x.id))
        self.assertEqual(ledger.verify(client, row, False), str(x.id))
        client.create_transfers.assert_called_once()
        with self.assertRaisesRegex(ValueError, "readback"):
            ledger.verify(client, (*row[:-1], 1700), False)
        self.assertNotEqual(ledger.build(("other", *row[1:]))[1].id, x.id)


class ExternalLedger(unittest.TestCase):
    def test_separate_worker(self):
        with patch.dict(
            os.environ,
            dict(TB_WORKER="external", DAPR_PORT="3500", KAFKA="broker"),
            clear=True,
        ):
            self.assertEqual(set(b.targets()), {"dapr", "tigerbeetle"})
            self.assertEqual(b.local_targets(), ["dapr"])
