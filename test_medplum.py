import datetime as dt
import json, os, tempfile, unittest, uuid
from pathlib import Path
from unittest.mock import Mock, patch
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from flask import Flask
from test_app import main
import medplum_sync as sync
from medplum_bridge import Bridge, remap, linked
from medplum_client import Client, Retry, rid, endpoint


class Exchange(unittest.TestCase):
    def setUp(self):
        self.tenant = uuid.uuid4().hex
        self.end = str(sync.today() + dt.timedelta(days=5))
        self.cfg = dict(
            tenant=self.tenant,
            route="example",
            expires=self.end,
            writeback=True,
            types=["Patient", "ExplanationOfBenefit", "Task", "Observation"],
        )
        self.data = dict(
            action="request",
            eob="e1",
            patient="p1",
            expires=self.end,
            due=self.end,
            consent="ref",
            reason="Authorization",
            amount="12.23",
            owner="Analyst",
            purpose="authorization",
        )
        self.actor = "a"
        self.roles = ["admin", "interop_operator", "interop_reviewer"]
        app = Flask("test")
        sync.install(
            app,
            main.db,
            lambda: (self.tenant, self.actor, self.roles),
            main.products_for,
            True,
            lambda: self.cfg,
        )
        self.c = app.test_client()

    def post(self, code=200, **data):
        res = self.c.post("/interoperability", json=data)
        self.assertEqual(res.status_code, code)
        return res.json

    def latest(self):
        return self.c.get("/interoperability").json["jobs"][0]

    def test_roles_and_revisions(self):
        job = self.post(**self.data)
        self.post(409, **self.data)
        approve = dict(action="approve", id=job["id"], rev=1)
        self.post(422, **approve)
        self.actor = "b"
        self.roles = ["admin", "interop_operator"]
        self.post(403, **approve)
        self.roles = ["admin", "interop_reviewer"]
        self.post(**approve)
        self.post(409, **approve)
        self.post(422, action="send", id=job["id"], rev=2)
        self.post(action="revoke", id=job["id"], rev=2)
        self.assertFalse(
            sync.once(main.db, main.change, main.products_for, self.cfg, Mock())
        )
        self.tenant = "other"
        self.assertEqual(self.c.get("/interoperability").json, {"enabled": False})
        self.post(403, **approve)

    def test_revocation_during_pull(self):
        job = self.post(**self.data)
        self.actor = "b"
        self.post(action="approve", id=job["id"], rev=1)
        bridge = Mock()

        def cancel(records, active):
            self.post(action="revoke", id=job["id"], rev=self.latest()["rev"])
            active()

        bridge.sync.side_effect = cancel
        with self.assertRaises(sync.Conflict):
            sync.once(main.db, main.change, main.products_for, self.cfg, bridge)
        self.assertEqual(self.latest()["phase"], "Revoked")

    def test_retry_then_hold_changed_approval(self):
        job = self.post(**self.data)
        self.actor = "b"
        self.post(action="approve", id=job["id"], rev=1)
        bridge = Mock()
        bridge.sync.side_effect = Retry()
        sync.once(main.db, main.change, main.products_for, self.cfg, bridge)
        self.assertEqual(self.latest()["attempts"], 1)
        self.cfg["writeback"] = False
        with main.db() as q:
            q("UPDATE fhir_jobs SET due=0 WHERE tenant=?", (self.tenant,))
        sync.once(main.db, main.change, main.products_for, self.cfg, bridge)
        self.assertEqual(self.latest()["phase"], "Held")
        self.assertEqual(bridge.sync.call_count, 1)

    def test_restricted_selection(self):
        for extra in (
            dict(patient="../a"),
            dict(expires="2020-01-01"),
            dict(consent=""),
            dict(additional=[dict(type="Binary", id="x")]),
            dict(additional=[dict(type="Observation", id="x")] * 2),
        ):
            self.post(422, **{**self.data, **extra})
        self.cfg["writeback"] = False
        self.post(422, **self.data)

    def test_patient_boundary(self):
        source, target = Mock(base="a"), Mock(base="b")
        target.lookup.return_value = None
        bridge = Bridge(source, target, "test", "project")
        p = dict(resourceType="Patient", id="p1")
        for item in (
            dict(
                resourceType="Observation", id="o", subject=dict(reference="Patient/p2")
            ),
            dict(p, id="p2"),
            dict(
                resourceType="Task",
                id="t",
                **{"for": dict(reference="Patient/p1")},
                focus=dict(reference="Patient/p2")
            ),
        ):
            with self.assertRaises(ValueError):
                bridge.mirror([p, item], "Patient/p1")
        target.transaction.assert_not_called()
        with self.assertRaises(ValueError):
            linked(dict(p, meta=dict(tag=[dict(code="SUBSETTED")])), "Patient/p1")
        with self.assertRaises(ValueError):
            remap({"photo": [{"data": "blob"}]}, {}, "x")
        self.assertEqual(
            remap(
                {
                    "attachment": {
                        "contentType": "text/plain",
                        "url": "https://example.invalid",
                    }
                },
                {},
                "x",
            ),
            {"attachment": {"contentType": "text/plain"}},
        )

    def test_transport(self):
        for bad in ["..", ".", "/x", "x?y", "x#y", "a" * 65]:
            with self.assertRaises(ValueError):
                rid(bad)
        for bad in [
            "http://127.0.0.1",
            "https://user@example.invalid",
            "https://example.invalid?x=y",
        ]:
            with self.assertRaises(ValueError):
                endpoint(bad, False)
        client = Client(
            "https://api.example.invalid/fhir/R4",
            "https://api.example.invalid/oauth2/token",
            "id",
            "test",
        )
        client.call = Mock(
            return_value=dict(resourceType="Bundle", type="searchset", entry=[{}, {}])
        )
        with self.assertRaises(ValueError):
            client.lookup("Task", dict(system="a", value="b"))
        with patch(
            "medplum_client.json_request",
            side_effect=[
                dict(access_token="test"),
                dict(project=dict(superAdmin=True, id="root")),
            ],
        ):
            with self.assertRaises(ValueError):
                client.project()

    def test_smart_assertion(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with tempfile.TemporaryDirectory() as folder, patch(
            "medplum_client.json_request", return_value=dict(access_token="example")
        ) as send:
            path = Path(folder) / "test.pem"
            path.write_bytes(
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            client = Client(
                "https://ehr.example.invalid",
                "https://auth.example.invalid/token",
                "service",
                scope="system/Patient.r",
                kid="key",
                private_key=path,
            )
            client.headers()
            client.headers()
            send.assert_called_once()
            form = send.call_args.kwargs["data"]
            self.assertNotIn("client_secret", form)
            claims = jwt.decode(
                form["client_assertion"],
                key.public_key(),
                algorithms=["RS384"],
                audience=client.token_url,
            )
            self.assertEqual(claims["sub"], "service")

    def test_pinned_config(self):
        cfg = json.loads(Path("deploy/medplum/route.example.json").read_text())
        cfg["expires"] = self.end
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "route.json"
            with patch.dict(
                os.environ,
                MEDOPS_INTEROP_CONFIG=str(path),
                MEDOPS_INTEROP_DIGEST=sync.digest(cfg),
            ):
                path.write_text(json.dumps(cfg))
                self.assertEqual(sync.profile(), cfg)
                path.write_text(json.dumps(dict(cfg, writeback=True)))
                with self.assertRaises(ValueError):
                    sync.profile()
