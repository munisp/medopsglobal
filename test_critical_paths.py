import asyncio, base64, json, os, sys, time, unittest
from unittest.mock import AsyncMock, Mock, patch

from test_app import main
import access, readiness, stream, token_crypto, worker


KEY = base64.b64encode(b"q" * 32).decode()


class CriticalPaths(unittest.TestCase):
    def test_encrypted_login_session_and_legacy_upgrade(self):
        env = {"TOKEN_ENCRYPTION_KEYS": json.dumps({"one": KEY}), "TOKEN_ENCRYPTION_ACTIVE": "one"}
        with patch.dict(os.environ, env, clear=False), main.db() as q:
            q("INSERT INTO logins VALUES(?,?,?)", ("encrypted", token_crypto.encrypt("access-token"), int(time.time()) + 60))
            q("INSERT INTO logins VALUES(?,?,?)", ("legacy", "legacy-token", int(time.time()) + 60))
        with patch.dict(os.environ, env, clear=False), patch.dict(main.app.config, {"SECRET_KEY": "test-secret"}, clear=False), main.app.test_request_context() as ctx:
            from flask import session
            session["sid"] = "encrypted"
            self.assertEqual(access.token(main.db), "access-token")
            session["sid"] = "legacy"
            self.assertEqual(access.token(main.db), "legacy-token")
            with main.db() as q:
                stored = q("SELECT token FROM logins WHERE sid='legacy'").fetchone()[0]
                self.assertNotEqual(stored, "legacy-token")

    def test_temporal_cycle_and_workflow(self):
        async def run():
            with patch("main.sweep") as sweep, patch("integrations.beat") as beat, patch("healthcheck.beat"):
                await worker.cycle()
                sweep.assert_called_once()
                beat.assert_called_once()
            with patch("temporalio.workflow.execute_activity", new=AsyncMock()), patch("temporalio.workflow.sleep", new=AsyncMock()), patch("temporalio.workflow.continue_as_new") as continued:
                await worker.Operations().run()
                continued.assert_called_once()
        asyncio.run(run())

    def test_worker_start_and_serve_paths(self):
        async def run():
            client = Mock()
            client.start_workflow = AsyncMock()
            runner = Mock()
            runner.run = AsyncMock()
            with patch("worker.Client.connect", new=AsyncMock(return_value=client)), patch("worker.Worker", return_value=runner), patch("healthcheck.beat"), patch.dict(os.environ, {"TEMPORAL": "localhost:7233"}, clear=False), patch.object(sys, "argv", ["worker.py", "start"]):
                await worker.run()
                client.start_workflow.assert_awaited_once()
                runner.run.assert_not_awaited()
            with patch("worker.Client.connect", new=AsyncMock(return_value=client)), patch("worker.Worker", return_value=runner), patch("healthcheck.beat"), patch.dict(os.environ, {"TEMPORAL": "localhost:7233"}, clear=False), patch.object(sys, "argv", ["worker.py", "serve"]):
                await worker.run()
                runner.run.assert_awaited_once()
        asyncio.run(run())

    def test_readiness_full_profile_and_failures(self):
        env = {
            "MODE": "deployed", "SCHEDULER": "temporal", "TEMPORAL_TLS": "1",
            "OUTBOX_MODE": "dedicated", "KAFKA_CONSUMER": "1", "AUTOMATION_TENANT": "t",
            "REDIS_URL": "rediss://cache", "FHIR_TOKEN": "t", "FHIR_URL": "https://fhir", "FHIR_TENANT": "t",
            "OPENSEARCH": "https://search", "DAPR_PORT": "3500", "KAFKA": "kafka",
            "BILLING_MODE": "test", "STRIPE_KEY": "sk_test_fixture",
        }
        status = {"warnings": [], "enabled": ["kafka"], "delivery": [{"destination": "kafka", "state": "sent"}]}
        with patch("readiness.inspect", return_value=[]):
            result = readiness.assess(env, status, {"rev": 1, "redis": 1, "kafka": 1})
            self.assertEqual(result["decision"], "STAGING CHECK PASSED")
            status["warnings"] = ["stale"]
            self.assertIn("stale", readiness.assess(env, status, {"rev": 1})["issues"])
            self.assertEqual(readiness.assess({})["decision"], "BLOCKED")

    def test_kafka_consumer_commit_and_heartbeat(self):
        message = Mock()
        message.error.return_value = None
        consumer = Mock()
        consumer.poll.side_effect = [message, None, None]
        loops = 0
        def stop():
            nonlocal loops
            loops += 1
            return loops > 3
        with patch.dict(os.environ, {"KAFKA": "localhost:9092"}, clear=False), patch("confluent_kafka.Consumer", return_value=consumer), patch("stream.record", return_value=True) as record, patch("integrations.beat"), patch("healthcheck.beat"), patch("time.monotonic", side_effect=[0, 20, 21, 22, 23]):
            stream.consume(main.db, "group", stop)
        consumer.subscribe.assert_called_once()
        consumer.commit.assert_called_once_with(message=message, asynchronous=False)
        consumer.close.assert_called_once()
        record.assert_called_once()
    def test_oidc_login_callback_logout_and_bearer(self):
        from flask import Flask
        env = {
            "PUBLIC_URL": "https://medops.example", "COOKIE_KEY": "c" * 32, "OIDC_SECRET": "secret",
            "TOKEN_ENCRYPTION_KEYS": json.dumps({"one": KEY}), "TOKEN_ENCRYPTION_ACTIVE": "one",
        }
        oidc = Mock()
        oidc.authorize_redirect.return_value = "redirect"
        oidc.authorize_access_token.return_value = {"access_token": "oidc-token", "expires_in": 3600}
        oauth = Mock()
        oauth.register.return_value = oidc
        app = Flask(__name__)
        with main.db() as q:
            q("DELETE FROM logins")
        with patch.dict(os.environ, env, clear=False), patch("access.OAuth", return_value=oauth):
            access.install(app, main.db, "https://id.example", client_id="medops-global")
            client = app.test_client()
            self.assertEqual(client.get("/login?portal=patient").get_data(as_text=True), "redirect")
            self.assertEqual(client.get("/callback").status_code, 302)
            self.assertEqual(client.post("/logout", headers={"Origin": "https://medops.example"}).status_code, 204)
            with main.db() as q:
                self.assertFalse(q("SELECT 1 FROM logins WHERE token IS NOT NULL").fetchone())
        with main.app.test_request_context(headers={"Authorization": "Bearer direct-token"}):
            self.assertEqual(access.token(main.db), "direct-token")

    def test_readiness_database_observation(self):
        connection = Mock()
        connection.execute.return_value.fetchone.return_value = [7]
        manager = Mock()
        manager.__enter__ = Mock(return_value=connection)
        manager.__exit__ = Mock(return_value=False)
        status = {"warnings": [], "enabled": [], "delivery": []}
        with patch.dict(os.environ, {"AUTOMATION_TENANT": "tenant", "DATABASE_URL": "postgresql://db"}, clear=False), patch("psycopg.connect", return_value=manager), patch("stream.cache_revision", return_value=7), patch("integrations.status", return_value=status), patch("stream.activity", return_value=[{"latest": 7}]):
            observed, revisions = readiness.observe()
            self.assertEqual(observed, status)
            self.assertEqual(revisions, {"rev": 7, "redis": 7, "kafka": 7})
            self.assertTrue(connection.read_only)


if __name__ == "__main__":
    unittest.main()
