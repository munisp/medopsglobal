import base64, json, os, tempfile, unittest
from unittest.mock import patch

from test_app import main
import schema, audit, token_crypto, preflight, billing, observability, healthcheck, retention, migrate


KEY = base64.b64encode(b"k" * 32).decode()
AUDIT_KEY = base64.b64encode(b"a" * 32).decode()


class Hardening(unittest.TestCase):
    def test_normalized_backfill_and_atomic_audit(self):
        env = {"STORAGE_MODE": "normalized", "AUDIT_SIGNING_KEY": AUDIT_KEY}
        with patch.dict(os.environ, env, clear=False):
            with main.db() as q:
                schema.backfill(q)
            fields = dict(name="normalized", payer="payer", amount="12", reason="Eligibility", owner="owner", due="2030-01-01")
            state, rev = main.change("normalized-tenant", "author", "new", fields, 0, "normalized-key")
            self.assertEqual(rev, 1)
            self.assertTrue(state["items"])
            with main.db() as q:
                saved = q("SELECT body FROM spaces WHERE tenant=?", ("normalized-tenant",)).fetchone()
                self.assertEqual(json.loads(saved[0])["items"], [])
                rows = q("SELECT body FROM claim_records WHERE tenant=? ORDER BY ordinal", ("normalized-tenant",)).fetchall()
                self.assertEqual(len(rows), len(state["items"]))
                self.assertTrue(audit.verify(q, "normalized-tenant"))
            loaded, loaded_rev = main.change("normalized-tenant", "reader")
            self.assertEqual(loaded_rev, rev)
            self.assertEqual([x["id"] for x in loaded["items"]], [x["id"] for x in state["items"]])

    def test_audit_tamper_detection_and_redaction(self):
        with patch.dict(os.environ, {"AUDIT_SIGNING_KEY": AUDIT_KEY}, clear=False), main.db() as q:
            audit.record(q, "audit-tenant", "actor", "test", metadata={"token": "do-not-store", "safe": "yes"})
            row = q("SELECT metadata FROM audit_events WHERE tenant=?", ("audit-tenant",)).fetchone()
            self.assertNotIn("do-not-store", row[0])
            self.assertTrue(audit.verify(q, "audit-tenant"))
            q("UPDATE audit_events SET metadata='{}' WHERE tenant=?", ("audit-tenant",))
            self.assertFalse(audit.verify(q, "audit-tenant"))

    def test_session_token_encryption_and_rotation(self):
        env = {"TOKEN_ENCRYPTION_KEYS": json.dumps({"one": KEY, "two": base64.b64encode(b"z" * 32).decode()}), "TOKEN_ENCRYPTION_ACTIVE": "one"}
        with patch.dict(os.environ, env, clear=False):
            encrypted = token_crypto.encrypt("sensitive-access-token")
            self.assertNotIn("sensitive-access-token", encrypted)
            self.assertEqual(token_crypto.decrypt(encrypted), "sensitive-access-token")
            os.environ["TOKEN_ENCRYPTION_ACTIVE"] = "two"
            rotated = token_crypto.encrypt("second-token")
            self.assertEqual(token_crypto.decrypt(rotated), "second-token")
            self.assertEqual(token_crypto.decrypt(encrypted), "sensitive-access-token")

    def test_production_preflight_requires_transport_and_key_controls(self):
        env = {
            "DATABASE_URL": "postgresql://db.example/medops?sslmode=verify-full",
            "PUBLIC_URL": "https://medops.example",
            "OIDC_ISSUER": "https://id.example/realm",
            "OIDC_SECRET": "oidc-secret",
            "COOKIE_KEY": "c" * 32,
            "STRIPE_KEY": "sk_test_fixture",
            "STRIPE_WEBHOOK": "whsec_fixture",
            "TOKEN_ENCRYPTION_KEYS": json.dumps({"one": KEY}),
            "TOKEN_ENCRYPTION_ACTIVE": "one",
            "AUDIT_SIGNING_KEY": AUDIT_KEY,
            "METRICS_TOKEN": "m" * 32,
            "STORAGE_MODE": "normalized",
            "BILLING_MODE": "test",
            **{"PRICE_" + x.upper(): "price_" + x for x in billing.PLANS},
        }
        self.assertEqual(preflight.inspect(env, billing.PLANS), [])
        env["DATABASE_URL"] = "postgresql://db.example/medops?sslmode=require"
        self.assertIn("Postgres requires sslmode=verify-full", preflight.inspect(env, billing.PLANS))
    def test_metrics_request_identity_and_rate_limit(self):
        client = main.app.test_client()
        with patch.dict(os.environ, {"METRICS_TOKEN": "m" * 32, "RATE_LIMIT_READ": "2"}, clear=False):
            observability._LIMITS.clear()
            first = client.get("/api")
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first.headers["X-Request-ID"])
            self.assertIn("00-", first.headers["traceparent"])
            self.assertEqual(client.get("/api").status_code, 200)
            self.assertEqual(client.get("/api").status_code, 429)
            observability._LIMITS.clear()
            denied = client.get("/metrics")
            self.assertEqual(denied.status_code, 403)
            observability._LIMITS.clear()
            metrics = client.get("/metrics", headers={"Authorization": "Bearer " + "m" * 32})
            self.assertEqual(metrics.status_code, 200)
            self.assertIn("medops_http_requests_total", metrics.get_data(as_text=True))
            self.assertIn("medops_schema_current 1", metrics.get_data(as_text=True))

    def test_worker_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"MEDOPS_HEALTH_DIR": tmp}, clear=False):
            self.assertFalse(healthcheck.check("worker"))
            healthcheck.beat("worker")
            self.assertTrue(healthcheck.check("worker"))
    def test_retention_and_legal_hold(self):
        import time
        old = int(time.time()) - 40 * 86400
        with main.db() as q:
            q("INSERT INTO command_keys(tenant,token,fingerprint,rev,created) VALUES(?,?,?,?,?)", ("retention", "old", "digest", 1, old))
            retention.set_policy(q, "retention", "reviewer", "command_keys", 30, False)
        removed = retention.enforce(main.db)
        self.assertEqual(removed["retention:command_keys"], 1)
        with main.db() as q:
            q("INSERT INTO command_keys(tenant,token,fingerprint,rev,created) VALUES(?,?,?,?,?)", ("retention", "held", "digest", 2, old))
            retention.set_policy(q, "retention", "reviewer", "command_keys", 30, True)
        self.assertEqual(retention.enforce(main.db), {})
        with main.db() as q:
            self.assertEqual(q("SELECT count(*) FROM command_keys WHERE tenant='retention'").fetchone()[0], 1)
    def test_controlled_migration_entrypoint(self):
        with patch.dict(os.environ, {"STORAGE_MODE": "normalized"}, clear=False):
            report = migrate.run("upgrade")
            self.assertTrue(report["schema_current"])
            self.assertEqual(report["storage_mode"], "normalized")
            self.assertEqual(len(report["migrations"]), schema.CURRENT)
    def test_audit_preserves_identity_failure_response(self):
        from flask import Flask
        app = Flask(__name__)
        @app.get("/api")
        def protected():
            return {"error": "unauthorized"}, 401
        def denied():
            from flask import abort
            abort(401)
        audit.install(app, main.db, denied)
        with patch.dict(os.environ, {"AUDIT_SIGNING_KEY": AUDIT_KEY, "MODE": "deployed"}, clear=False):
            self.assertEqual(app.test_client().get("/api").status_code, 401)


if __name__ == "__main__":
    unittest.main()
