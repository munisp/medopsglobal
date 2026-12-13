import os, datetime as dt, unittest, uuid, json, time, base64
from unittest.mock import patch, Mock
from test_app import main
import experience as ux, notifications, stream, integrations


class Experience(unittest.TestCase):
    def setUp(self):
        self.client = main.app.test_client()
        self.tenant = uuid.uuid4().hex
        self.subject = "viewer"
        self.actor = "manager"
        self.roles = ["admin"]
        self.patch = patch.object(
            main,
            "identity",
            side_effect=lambda portal=None: (
                self.tenant,
                self.subject if portal else self.actor,
                [portal] if portal else self.roles,
            ),
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.claim = self.client.get("/api").json["rows"][0]["id"]

    def post(self, url, data, key=None):
        return self.client.post(
            url, json=data, headers={"Idempotency-Key": key or uuid.uuid4().hex}
        )

    def act(self, action, **p):
        return self.post(
            "/api",
            dict(
                action=action,
                rev=self.client.get("/api").json["rev"],
                fields=dict(id=self.claim, **p),
            ),
        )

    def test_portals(self):
        for role in ux.EXTERNAL:
            path = "/portal-data/" + role
            self.assertEqual(self.client.get(path).json["records"], [])
            self.assertEqual(
                self.act(
                    "share_claim",
                    role=role,
                    subject=self.subject,
                    authorization="verified",
                    expires=str(main.today() + dt.timedelta(days=10)),
                ).status_code,
                200,
            )
            row = self.client.get(path).json["records"][0]
            self.assertNotIn("owner", row)
            self.assertNotIn("proof", row)
            self.assertEqual("disputed" in row, role == "payer")
            self.assertEqual("due" in row, role != "patient")
            share = row["share"]
            self.subject = "other"
            self.assertEqual(self.post(path, dict(share=share)).status_code, 403)
            self.assertEqual(self.client.get(path).json["records"], [])
            self.subject = "viewer"
            self.assertEqual(self.post(path, dict(share=share)).status_code, 200)
            self.assertEqual(self.post(path, dict(share=share)).status_code, 403)
            self.assertEqual(
                self.act("finish_request", share=share, reference="review").status_code,
                200,
            )
            self.assertTrue(
                self.client.get(path).json["records"][0]["journey"][0]["completed"]
            )
            self.assertEqual(self.act("revoke_share", share=share).status_code, 200)
            self.assertFalse(self.client.get(path).json["records"])

    def test_mobile(self):
        task = self.client.get("/mobile/tasks").json
        self.assertEqual(task["tasks"][0]["id"], self.claim)
        ticket = dict(
            rev=task["revision"],
            fields=dict(id=self.claim, category="Supervisor review"),
            action="escalate",
        )
        key = uuid.uuid4().hex
        for _ in range(2):
            self.assertEqual(
                self.post("/mobile/tasks", ticket, key).json["revision"], 1
            )
        self.assertEqual(self.post("/mobile/tasks", ticket).status_code, 409)
        self.assertEqual(
            self.post("/mobile/tasks", dict(ticket, action="payment")).status_code, 400
        )
        self.assertEqual(
            self.act("handle_alert", decision="Acknowledge").status_code, 200
        )
        self.assertEqual(
            self.act("handle_alert", decision="Resolve", reference="ok").json[
                "experience"
            ]["alerts"],
            [],
        )
        self.assertEqual(
            self.post(
                "/mobile/tasks",
                dict(rev=3, action="prepare", fields=dict(id=self.claim, proof="X")),
            ).json["tasks"][0]["status"],
            "Review",
        )
        self.assertEqual(
            self.post(
                "/mobile/tasks",
                dict(
                    rev=4,
                    action="note",
                    fields=dict(
                        id=self.claim, owner="qa", due="2030-01-01", note="assignment"
                    ),
                ),
            ).status_code,
            200,
        )
        self.assertEqual(
            len(self.client.get("/journey/" + self.claim).json["events"]), 5
        )
        self.roles = ["reader"]
        self.assertEqual(self.client.get("/mobile/tasks").status_code, 403)
        self.assertEqual(self.act("share_claim").status_code, 403)
        self.roles = ["operator"]
        self.assertEqual(self.act("map_region").status_code, 403)
        self.tenant = uuid.uuid4().hex
        self.assertEqual(self.client.get("/journey/" + self.claim).status_code, 404)

    def test_layout(self):
        p = dict(
            mode="Finance",
            group="owner",
            cards=[1, 0],
            reports=[
                dict(
                    name="open",
                    group="payer",
                    measure="count",
                    filter="",
                    status="Open",
                )
            ],
        )
        self.assertEqual(self.post("/layout", p).json, p)
        self.assertEqual(self.post("/layout", dict(p, cards=[1, 1])).status_code, 400)
        self.assertEqual(self.client.get("/layout").json, p)
        self.actor = "other"
        self.assertEqual(self.client.get("/layout").json, {})

    def test_geography(self):
        p = dict(members=[dict(provider="A")] * 11 + [dict(provider="B")])
        self.assertEqual(
            ux.geography(p, {"A": {"region": "MD"}}, 11),
            [dict(region="MD", members=11), dict(region="Unknown", members=None)],
        )

    def test_net(self):
        rows = [dict(cents=600, day=f"2026-{n:02d}-01") for n in range(1, 7)]
        rows[0]["reversed"] = "2026-06-01"
        trend = ux.trend([dict(postings=rows)], dt.date(2026, 7, 10))
        self.assertEqual(trend["months"][-1]["net"], 0)
        self.assertEqual(trend["forecast"]["estimate"], 400)
        self.assertEqual(trend["forecast"]["mae"], 200)
        self.assertIsNone(ux.trend([], main.today())["forecast"])

    def test_assistant(self):
        question = "How many claims by owner?"
        r = self.post("/analytics-intent", dict(question=question)).json
        self.assertEqual(r["spec"]["measure"], "count")
        self.assertEqual(
            self.post(
                "/analytics-intent", dict(question="by payer", previous=r["spec"])
            ).json["spec"]["measure"],
            "count",
        )
        with patch.dict(
            os.environ,
            MEDOPS_ANALYTICS_MODEL="enabled",
            MODEL_URL="https://model.invalid",
            MODEL_NAME="test",
            MODEL_PROTOCOL="chat",
        ), patch("experience.requests.post") as model:
            model.return_value.json.return_value = dict(
                choices=[dict(message=dict(content=json.dumps(r["spec"])))]
            )
            self.assertEqual(
                ux.intent(question + " PatientXYZ", {})["source"], "Model-assisted"
            )
            self.assertNotIn("PatientXYZ", str(model.call_args))
            model.return_value.json.return_value = {}
            self.assertEqual(ux.intent(question, {})["source"], "Local fallback")

    def test_verified_kafka(self):
        self.act("escalate", category="Deadline")
        with main.db() as q:
            raw = q(
                "SELECT body FROM events WHERE tenant=?", (self.tenant,)
            ).fetchone()[0]
        msg = Mock()
        projection = integrations.projection(self.tenant, raw)
        msg.value.return_value = json.dumps(projection).encode()
        msg.key.return_value = projection["workspace"].encode()
        self.assertTrue(stream.record(main.db, msg))
        self.assertEqual(self.client.get("/live-revision").json["observed"], 1)

    def test_push(self):
        def b64(n):
            return base64.urlsafe_b64encode(bytes(n)).decode()

        p = dict(
            endpoint="https://fcm.googleapis.com/push/demo",
            keys=dict(p256dh=b64(65), auth=b64(16)),
        )
        with patch.dict(
            os.environ,
            OIDC_ISSUER="local",
            MEDOPS_VAPID_PUBLIC="public",
            MEDOPS_VAPID_PRIVATE="demo",
            MEDOPS_VAPID_CONTACT="mailto:test@example.invalid",
            MEDOPS_PILOT="",
        ), patch("pywebpush.webpush") as send:
            send.return_value.status_code = 201
            self.assertEqual(
                self.post(
                    "/push-device", dict(enable=True, subscription=p)
                ).status_code,
                200,
            )
            self.act("escalate", category="Deadline")
            notifications.drain(main.db)
            self.assertEqual(
                send.call_args.kwargs["data"], "Review the MedOps workspace"
            )
            notifications.drain(main.db)
            self.assertEqual(send.call_count, 1)
            self.assertFalse(
                self.post("/push-device", dict(subscription=p, enable=False)).json[
                    "enabled"
                ]
            )


class PortalIdentity(unittest.TestCase):
    def test_portal_cannot_inherit_staff_access(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        verifier = Mock()
        verifier.get_signing_key_from_jwt.return_value.key = signer.public_key()
        client = main.app.test_client()
        tenant = uuid.uuid4().hex
        state, _ = main.change(tenant, "operator")
        claim = state["items"][0]["id"]
        main.change(
            tenant,
            "staff",
            "share_claim",
            dict(
                id=claim,
                subject="person",
                role="patient",
                authorization="ref",
                expires=str(main.today() + dt.timedelta(days=3)),
            ),
        )
        issuer = "https://id.invalid"

        def headers(*roles):
            payload = dict(
                sub="person",
                tenant=tenant,
                iss=issuer,
                aud=main.d.slug,
                exp=int(time.time()) + 180,
                resource_access={main.d.slug: dict(roles=list(roles))},
            )
            return {
                "Authorization": "Bearer "
                + jwt.encode(payload, signer, algorithm="RS256")
            }

        with patch.object(main, "issuer", issuer), patch.object(
            main, "jwks", verifier, create=True
        ), patch.object(main, "jwt", jwt, create=True), patch.dict(
            os.environ, REQUIRE_PAYMENT="0"
        ):
            patient = headers("patient")
            self.assertEqual(
                len(
                    client.get("/portal-data/patient", headers=patient).json["records"]
                ),
                1,
            )
            for url in (
                "/api",
                "/live-revision",
                "/mobile/tasks",
                "/portal-data/payer",
                "/journey/" + claim,
            ):
                self.assertIn(client.get(url, headers=patient).status_code, (401, 403))
            for role in [("admin",), ("patient", "admin"), ("provider",)]:
                self.assertIn(
                    client.get(
                        "/portal-data/patient", headers=headers(*role)
                    ).status_code,
                    (401, 403),
                )
            with patch.object(
                main, "today", return_value=main.today() + dt.timedelta(days=4)
            ):
                self.assertEqual(
                    client.get("/portal-data/patient", headers=patient).json["records"],
                    [],
                )
