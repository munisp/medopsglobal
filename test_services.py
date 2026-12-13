import unittest, os, uuid, time, json, hmac, hashlib
from unittest.mock import patch, Mock
from test_app import main, d
import billing, agents, specialist


class Services(unittest.TestCase):
    def setUp(self):
        self.client = main.app.test_client()
        self.ref = uuid.uuid4().hex
        self.tenant = "t" + self.ref
        self.plan = next(iter(billing.PLANS))
        self.now = int(time.time())
        self.state, _ = main.change(self.tenant, "owner")
        self.subject = "org"
        if billing.CARE:
            self.subject = self.state["items"][2]["id"]
            main.change(
                self.tenant,
                "owner",
                "consent",
                dict(id=self.subject, proof="synthetic"),
            )
        self.patch = patch.dict(
            os.environ,
            {
                "STRIPE_WEBHOOK": "fixture",
                "PRICE_" + self.plan.upper(): "price_test",
                "BILLING_MODE": "test",
            },
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)
        with main.db() as q:
            self.order, _ = billing.reserve(
                q, self.tenant, self.subject, self.plan, self.now
            )

    def event(self, kind="invoice.paid"):
        obj = dict(
            id="inv" + self.ref,
            customer="cus" + self.ref,
            subscription="sub" + self.ref,
            amount_paid=billing.PLANS[self.plan],
            currency="usd",
            parent=dict(subscription_details=dict(metadata=dict(order=self.order))),
            lines=dict(
                data=[
                    dict(
                        period=dict(end=self.now + 2592000),
                        pricing=dict(price_details=dict(price="price_test")),
                    )
                ]
            ),
        )
        return dict(
            object="event",
            id=uuid.uuid4().hex,
            type=kind,
            livemode=False,
            created=self.now,
            data=dict(object=obj),
        )

    def deliver(self, e, key=b"fixture"):
        data = json.dumps(e)
        sig = hmac.new(
            key, (str(self.now) + "." + data).encode(), hashlib.sha256
        ).hexdigest()
        return self.client.post(
            "/events/stripe",
            data=data,
            headers={"Stripe-Signature": f"t={self.now},v1={sig}"},
            content_type="application/json",
        )

    def test_duplicate_and_cancellation(self):
        event = self.event()
        self.assertEqual(self.deliver(event).status_code, 200)
        self.assertEqual(self.deliver(event).json["result"], "duplicate")
        self.assertEqual(self.deliver(self.event()).json["result"], "duplicate")
        s, _ = main.change(self.tenant, "bot", "tick", {})
        if billing.CARE:
            self.assertEqual(s["items"][2]["state"], "Active")
        with main.db() as q:
            self.assertTrue(billing.valid(q, self.tenant, self.subject))
            self.assertEqual(
                q(
                    "SELECT cents FROM journals WHERE tenant=? AND credit='Subscriptions'",
                    (self.tenant,),
                ).fetchall(),
                [(billing.PLANS[self.plan],)],
            )
        delete = self.event("customer.subscription.deleted")
        obj = delete["data"]["object"]
        obj["id"] = obj.pop("subscription")
        obj["metadata"] = dict(order=self.order)
        obj.pop("parent")
        self.assertEqual(self.deliver(delete).status_code, 200)
        with main.db() as q:
            self.assertFalse(billing.valid(q, self.tenant, self.subject))
        s, _ = main.change(self.tenant, "bot", "tick", {})
        if billing.CARE:
            self.assertEqual(s["items"][2]["state"], "Cancelled")

    def test_invoice_guards(self):
        event = self.event()
        self.assertEqual(self.deliver(event, b"bad").status_code, 400)
        event["livemode"] = True
        self.assertEqual(self.deliver(event).status_code, 400)
        event["livemode"] = False
        event["data"]["object"]["amount_paid"] = 5
        self.assertEqual(self.deliver(event).status_code, 400)
        with main.db() as q:
            self.assertFalse(billing.valid(q, self.tenant, self.subject))

    def test_failure_and_recovery(self):
        self.assertEqual(
            self.deliver(self.event("invoice.payment_failed")).status_code, 200
        )
        with main.db() as q:
            self.assertFalse(billing.valid(q, self.tenant, self.subject))
        self.assertEqual(self.deliver(self.event()).status_code, 200)
        with main.db() as q:
            self.assertTrue(billing.valid(q, self.tenant, self.subject))
            self.assertEqual(
                q(
                    "SELECT cents FROM journals WHERE tenant=? AND credit='Subscriptions'",
                    (self.tenant,),
                ).fetchall(),
                [(billing.PLANS[self.plan],)],
            )

    def test_refunds(self):
        paid = self.event()
        self.assertEqual(self.deliver(paid).status_code, 200)
        intent = "pi_" + self.ref

        def event(kind, obj):
            return self.deliver(dict(self.event(kind), data={"object": obj}))

        refund = dict(
            id="re_" + self.ref,
            payment_intent=intent,
            currency="usd",
            amount=250,
            status="succeeded",
        )
        self.assertEqual(event("refund.created", refund).json["result"], "review")
        self.assertEqual(event("refund.updated", refund).json["result"], "duplicate")
        link = dict(
            status="paid",
            currency="usd",
            payment={"type": "payment_intent", "payment_intent": intent},
            invoice=paid["data"]["object"]["id"],
        )
        self.assertEqual(event("invoice_payment.paid", link).json["result"], "linked")

        def review(who, key, op, tenant=None):
            with patch.object(
                main, "identity", return_value=(tenant or self.tenant, who, ["admin"])
            ):
                return self.client.post(
                    "/finance/adjustments",
                    json=dict(id=key, op=op, ticket="ticket", confirmed=True),
                ).status_code

        def item(kind):
            with patch.object(
                main, "identity", return_value=(self.tenant, "a", ["admin"])
            ):
                return next(
                    a["id"]
                    for a in self.client.get("/finance").json["adjustments"]
                    if a["kind"] == kind
                )

        key = item("refund")
        self.assertEqual(review("a", key, "propose", "other"), 409)
        self.assertEqual(review("a", key, "propose"), 200)
        self.assertEqual(review("a", key, "approve"), 409)
        self.assertEqual(review("b", key, "approve"), 200)
        self.assertEqual(review("b", key, "approve"), 409)
        dispute = dict(refund, id="dp_" + self.ref)
        for typ, kind in [
            ("funds_withdrawn", "dispute"),
            ("funds_reinstated", "restored"),
        ]:
            self.assertEqual(event("charge.dispute." + typ, dispute).status_code, 200)
            k = item(kind)
            self.assertEqual(review("a", k, "propose"), 200)
            self.assertEqual(review("b", k, "approve"), 200)
        with main.db() as q:
            self.assertEqual(
                q(
                    "SELECT count(*) FROM journals WHERE tenant=?", (self.tenant,)
                ).fetchone()[0],
                4,
            )

    def test_checkout(self):
        with patch.dict(
            os.environ, {"PUBLIC_URL": "https://test.invalid", "STRIPE_KEY": "fixture"}
        ), patch.object(
            billing, "remote", return_value={"url": "https://test.invalid/pay"}
        ) as m:
            with main.db() as q:
                q("UPDATE contracts SET tenant='sandbox' WHERE ref=?", (self.order,))
            if billing.CARE:
                s, _ = main.change("sandbox", "op")
                member = s["items"][2]
                if member["state"] == "Consent needed":
                    main.change(
                        "sandbox", "op", "consent", dict(id=member["id"], proof="ok")
                    )
                with main.db() as q:
                    q(
                        "UPDATE contracts SET subject=? WHERE ref=?",
                        (member["id"], self.order),
                    )
                self.subject = member["id"]
            for _ in range(2):
                self.assertEqual(
                    self.client.post(
                        "/billing", json=dict(plan=self.plan, subject=self.subject)
                    ).status_code,
                    200,
                )
            self.assertEqual(m.call_count, 1)

    def test_jobs(self):
        main.change(self.tenant, "bot", "tick", {})
        main.change(self.tenant, "bot", "tick", {})
        with main.db() as q:
            count = q(
                "SELECT count(*) FROM jobs WHERE tenant=?", (self.tenant,)
            ).fetchone()[0]
            self.assertEqual(count, len(self.state["items"]))
        agents.work(main.db, 100)
        with main.db() as q:
            self.assertEqual(
                q(
                    "SELECT count(*) FROM jobs WHERE tenant=? AND status='review'",
                    (self.tenant,),
                ).fetchone()[0],
                count,
            )

    def test_model_contract(self):
        with patch.dict(
            os.environ, {"MODEL_URL": "https://llm.invalid", "MODEL_NAME": "test"}
        ), patch("requests.post") as m:
            m.return_value.json.return_value = {
                "message": {
                    "content": '{"draft":"Check the evidence for the request."}'
                }
            }
            self.assertIn(
                "Check the evidence", agents.draft("review", dict(next="check"))
            )

    def test_connector(self):
        with patch.dict(
            os.environ, {"FHIR_URL": "https://example.invalid", "FHIR_TOKEN": "fixture"}
        ), patch("requests.get") as g, patch("requests.post") as post:
            p = dict(
                source="r1",
                id=self.state["items"][0]["id"],
                amount="450",
                due="2030-01-01",
                owner="me",
                reason="Eligibility",
            )
            if d.slug == "govwiniq":
                post.return_value.json.return_value = {
                    "results": [
                        {
                            "Award ID": "123",
                            "Recipient Name": "A",
                            "End Date": "2030-01-01",
                        }
                    ]
                }
            elif billing.CARE:
                g.return_value.json.return_value = {
                    "entry": [
                        {
                            "resource": dict(
                                resourceType="Slot",
                                schedule=dict(reference="Schedule/r1"),
                                start="2030-01-01",
                                status="free",
                            )
                        }
                    ]
                }
            else:
                g.return_value.json.return_value = dict(
                    resourceType="ExplanationOfBenefit",
                    id="r1",
                    status="active",
                    insurer=dict(display="Test"),
                )
            data = specialist.fetch(p)
            specialist.merge(self.state, p, data, main.today())
            self.assertTrue(data)


class Remit(unittest.TestCase):
    def test_review(self):
        s = d.seed(main.today())
        d.apply(
            s,
            "remit",
            {"edi": "ST*835*001~CLP*PT-100*1*100*10*0~CLP*404*4*999*0~"},
            main.today(),
        )
        self.assertEqual(s["remittance"][0]["paid_cents"], 1000)
        self.assertEqual(s["remittance"][1]["review"], "unmatched")
        self.assertEqual(s["items"][0]["paid"], 0)


class Boundaries(unittest.TestCase):
    def test_oidc_authorization(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        verifier = Mock()
        verifier.get_signing_key_from_jwt.return_value.key = key.public_key()
        t = "tenant-" + uuid.uuid4().hex
        claims = dict(
            sub="reader1",
            tenant=t,
            iss="https://identity.invalid",
            aud=d.slug,
            exp=int(time.time()) + 300,
            resource_access={d.slug: dict(roles=["reader"])},
        )
        client = main.app.test_client()
        with patch.object(main, "issuer", claims["iss"]), patch.object(
            main, "jwks", verifier, create=True
        ), patch.object(main, "jwt", jwt, create=True):

            def header():
                return {
                    "Authorization": "Bearer "
                    + jwt.encode(claims, key, algorithm="RS256"),
                    "Idempotency-Key": uuid.uuid4().hex,
                }

            self.assertEqual(client.get("/api", headers=header()).json["rows"], [])
            self.assertEqual(
                client.post(
                    "/api", headers=header(), json=dict(action="new", fields={}, rev=0)
                ).status_code,
                403,
            )
            self.assertEqual(client.get("/finance", headers=header()).status_code, 403)
            claims["aud"] = "unrelated"
            self.assertEqual(client.get("/api", headers=header()).status_code, 401)

    def test_retry(self):
        tenant = uuid.uuid4().hex
        main.change(tenant, "bot", "tick", {})
        with main.db() as q:
            jid = q("SELECT id FROM jobs WHERE tenant=? LIMIT 1", (tenant,)).fetchone()[
                0
            ]
            q("UPDATE jobs SET attempts=3,due=-1 WHERE id=?", (jid,))
        with patch.object(agents, "draft", side_effect=ValueError("fixture")):
            agents.work(main.db, 1)
        with main.db() as q:
            self.assertEqual(
                q("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0], "failed"
            )

    def test_notification(self):
        import ops

        with patch.dict(
            os.environ,
            {"OPS_WEBHOOK": "https://hooks.invalid", "OPS_SIGNING_KEY": "test"},
        ), patch("requests.post") as m:
            m.return_value.status_code = 204
            with main.db() as q:
                ops.notify(
                    q,
                    dict(
                        id=uuid.uuid4().hex,
                        at="test",
                        action="test",
                        actor="restricted data",
                    ),
                )
            ops.drain(main.db)
            ops.drain(main.db)
            self.assertEqual(m.call_count, 1)
            self.assertNotIn("restricted data", m.call_args.kwargs["data"])

    def test_draft_gate(self):
        ctx = dict(next="Check the original evidence and confirm availability.")
        self.assertIn("withheld", agents.quality(ctx, "Evidence:"))
        self.assertIn(
            "withheld",
            agents.quality(
                ctx, "Submit the original evidence and confirm availability."
            ),
        )
        self.assertIn(
            "Model draft",
            agents.quality(ctx, "Check evidence against the original request."),
        )

    def test_deployment_guard(self):
        from preflight import inspect

        errors = inspect({}, billing.PLANS)
        self.assertIn("DATABASE_URL missing", errors)
        self.assertIn(
            "Live billing is locked", inspect({"BILLING_MODE": "live"}, billing.PLANS)
        )
