import os, json, unittest, tempfile, hashlib, base64, uuid, datetime as dt
from pathlib import Path
from unittest.mock import patch, Mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_app import main
import model_router as router, readiness_ai as release, native_push as push, decision_support as advisor, recovery_models as models, experience

day = dt.date(2026, 12, 13)


class Advisor(unittest.TestCase):
    def setUp(self):
        self.tenant = uuid.uuid4().hex
        self.roles = ["admin"]
        p = patch.object(
            main, "identity", return_value=(self.tenant, "alex", self.roles)
        )
        p.start()
        self.addCleanup(p.stop)
        self.client = main.app.test_client()
        self.client.get("/api")

    def test_api(self):
        report = self.client.get("/decision-support").json
        self.assertIsNone(report["evaluation"])
        data = dict(id=report["rows"][0]["id"])
        self.assertEqual(
            len(self.client.post("/evidence-plan", json=data).json["order"]), 3
        )
        self.roles[:] = ["analyst"]
        self.assertEqual(self.client.post("/evidence-plan", json=data).status_code, 403)

    @patch.dict(os.environ, MEDOPS_MODELS="ergo,qwen,llama")
    def test_consensus(self):
        choice = dict(group="payer", status="Open", measure="count")
        with patch.object(
            router,
            "infer",
            side_effect=lambda name, msg: (
                choice if name != "ergo" else dict(choice, extra=1)
            ),
        ) as mock:
            result = experience.intent(
                "how many open claims by payer secretword 9898", {}
            )
            self.assertEqual(result["spec"], choice)
            self.assertIn("Consensus", result["source"])
            self.assertNotIn("secretword", str(mock.call_args_list))
        with patch.object(router, "infer", side_effect=TimeoutError):
            result = router.evidence(
                dict(reason="Authorization", state="Filed", paid=0)
            )
            self.assertEqual(result["method"], "Reference checklist")
            self.assertEqual(len(result["votes"]), 3)

    def test_providers(self):
        with patch("boto3.client") as factory, patch.dict(
            os.environ, MEDOPS_BEDROCK_APPROVED="no"
        ):
            with self.assertRaises(ValueError):
                router.infer("ergo", "hello")
            factory.assert_not_called()
            os.environ["MEDOPS_BEDROCK_APPROVED"] = "yes"
            call = factory.return_value.converse
            call.return_value = {"output": {"message": {"content": [{"text": "{}"}]}}}
            self.assertEqual(router.infer("ergo", "hello"), {})
            self.assertEqual(call.call_args.kwargs["modelId"], "us.amazon.ergo-1.0")
        with patch("model_router.requests.Session") as session:
            post = session.return_value.__enter__.return_value.post
            post.return_value.status_code = 200
            post.return_value.json.return_value = dict(message=dict(content="{}"))
            for name in ("qwen", "llama"):
                self.assertEqual(router.infer(name, "test"), {})
                self.assertEqual(
                    post.call_args.kwargs["json"]["model"], router.DEFAULT[name]
                )

    def test_delivery(self):
        sub = dict(provider="apns", token="a" * 64)
        with patch.dict(
            os.environ,
            OIDC_ISSUER="https://example.test",
            MEDOPS_NATIVE_PUSH="enabled",
            APNS_ENVIRONMENT="sandbox",
            APNS_TEAM="t",
            APNS_KEY_ID="k",
            APNS_KEY_FILE="f",
            APNS_TOPIC="test",
            FCM_PROJECT="sample-app",
        ):
            for enable in [True, False]:
                result = self.client.post(
                    "/mobile/device", json=dict(subscription=sub, enable=enable)
                )
                self.assertEqual(result.json, dict(enabled=enable))
            with patch.object(
                push, "apple_token", return_value="fixture"
            ), patch.object(push.httpx, "Client") as client:
                post = client.return_value.__enter__.return_value.post
                post.return_value.status_code = 410
                self.assertEqual(push.deliver(sub), 410)
                self.assertEqual(
                    post.call_args.kwargs["json"]["aps"]["alert"]["body"], push.BODY
                )
            with patch.object(
                push, "google_token", return_value="fixture"
            ), patch.object(push.requests, "post") as post:
                post.return_value.status_code = 404
                post.return_value.json.return_value = dict(
                    error=dict(details=[dict(errorCode="UNREGISTERED")])
                )
                self.assertEqual(push.deliver(dict(sub, provider="fcm")), 410)

    def test_operations(self):
        items = [
            dict(
                id=i,
                name="REF" + str(i),
                amount=100 if i else 9000,
                payer="a",
                specialty="Orthopedics",
                due=str(day + dt.timedelta(days=8)),
                opened=str(day - dt.timedelta(days=i)),
                owner="X" if i else "Y",
                state="Review",
                reason="Authorization" if i < 30 else "Eligibility",
            )
            for i in range(60)
        ]
        report = advisor.scan(items, day)
        self.assertEqual(len(report["shifts"]), 2)
        self.assertTrue(report["moves"])
        flags = [flag for row in report["rows"] for flag in row["flags"]]
        self.assertIn("Unusual disputed amount", flags)
        self.assertIn("Possible duplicate reference", flags)
        self.assertEqual(models.forecast([99] * 18)["mae"], 0)
        data = dict(cohort="a", sites=[[30, 40]], cells=[[32, 40, 11]], threshold_km=25)
        self.assertEqual(release.geography(data, {"a": 11})["remote"], 11)
        with self.assertRaises(ValueError):
            release.geography(data, {"a": 10})

    def test_approval(self):
        key = Ed25519PrivateKey.generate()

        def enc(s):
            return base64.b64encode(s).decode()

        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ,
            MODE="deployed",
            IMAGE="image",
            MEDOPS_AI_DIR=folder,
            MEDOPS_RELEASE_PUBLIC=enc(key.public_key().public_bytes_raw()),
        ):

            def write(kind, data):
                raw = json.dumps(
                    dict(
                        kind=kind,
                        tenant="t",
                        image="image",
                        owner="x",
                        reviewer="y",
                        approved=True,
                        issued=str(day),
                        expires=str(day + dt.timedelta(days=2)),
                        data=data,
                    )
                ).encode()
                Path(folder, kind + ".json").write_text(
                    json.dumps(dict(payload=enc(raw), signature=enc(key.sign(raw))))
                )

            write("portal-directory", {hashlib.sha256(b"alex").hexdigest(): "payer"})
            self.assertTrue(release.registered("t", "alex", "payer", day))
            self.assertFalse(release.registered("t", "alex", "patient", day))
            self.assertFalse(
                release.registered("t", "alex", "payer", day + dt.timedelta(days=2))
            )
            self.assertFalse(release.registered("other", "alex", "payer", day))
            self.assertEqual(release.check("t", day), list(release.GATES))

            from prepare_advisor import inventory

            reports = Path(folder, "evidence")
            reports.mkdir()
            for kind in release.GATES:
                report = dict(
                    kind=kind,
                    date=str(day),
                    passed=True,
                    tenant="t",
                    image="image",
                    environment="staging",
                    reference="sample",
                    holdout=4,
                    mae=1,
                    baseline=3,
                    errors=0,
                    requests=1000,
                    concurrency=20,
                    p95_ms=600,
                    target_ms=800,
                    evaluated={
                        name: dict(correct=15, cases=15)
                        for name in ("ergo", "qwen", "llama")
                    },
                )
                (reports / (kind + ".json")).write_text(json.dumps(report))
            write("launch-evidence", inventory(reports))
            self.assertEqual(release.check("t", day), [])
            (reports / "capacity.json").write_text("{}")
            self.assertEqual(release.check("t", day), ["capacity"])

    def test_preparation(self):
        import prepare_advisor as prep

        data = dict(
            cohort="c",
            sites=[[31, 21]],
            threshold_km=70,
            points=[[str(i), 30.1, 20.3] for i in range(11)] + [["other", 31, 21]],
        )
        self.assertEqual(prep.aggregate(data)["cells"], [[30, 20, 11]])
        roster = [dict(subject="test", role="payer")]
        with self.assertRaises(ValueError):
            prep.directory(roster + roster)
        self.assertTrue(
            prep.backtest({f"2022-{m:02}": 75 for m in range(1, 13)})["passed"]
        )

    def test_training(self):
        import importlib.util

        if not importlib.util.find_spec("torch"):
            self.skipTest("Requires offline trainer")
        import train_outcomes as training

        model = training.train(training.synthetic(), "example", day, True)
        self.assertTrue(model["approved_for_evaluation"])
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, MEDOPS_AI_DIR=folder, MEDOPS_OUTCOME_APPROVED="yes"
        ):
            for fixture in (True, False):
                model["synthetic"] = fixture
                raw = json.dumps(model).encode()
                Path(folder, "outcomes.json").write_bytes(raw)
                os.environ["MEDOPS_OUTCOME_DIGEST"] = hashlib.sha256(raw).hexdigest()
                self.assertEqual(models.load("example", day) is None, fixture)
                self.assertIsNone(models.load("other", day))
                self.assertIsNone(models.load("example", day + dt.timedelta(days=90)))
