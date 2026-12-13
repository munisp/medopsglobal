import unittest, datetime as dt, os, json, uuid, base64
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_app import main
import pop_review as pi, pop_engine as engine, pop_data as data, population, iq_bridge as iq, pathways as rq
from cms_v28 import digest


class Intelligence(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 12, 13)
        self.s = {}
        self.tenant = uuid.uuid4().hex
        self.act("pi_demo")
        self.plan = self.s["populations"][0]
        self.result = self.plan["pi"]["result"]
        self.task = next(
            i for i in rq.candidates(self.plan, "Risk") if i["kind"] == "Discovery"
        )

    def act(self, op, **kwargs):
        payload = dict(
            id=self.s.get("populations", [{}])[0].get("id"), ticket="training", **kwargs
        )
        pi.apply(self.s, op, payload, "reviewer", False, self.t, self.tenant, [])

    def risk(self, op, **kwargs):
        rq.apply(
            self.s,
            op,
            dict(
                product="Risk",
                id=self.plan["id"],
                ticket="test",
                task=self.task["id"],
                **kwargs
            ),
            "agent",
            False,
            self.t,
            self.tenant,
        )

    def test_denominators(self):
        r = self.result
        self.assertEqual(
            r["population_progress"], engine.ratio(r["recaptured"], r["expected"])
        )
        self.assertEqual(r["recapture_rate"], engine.ratio(r["recaptured"], r["prior"]))
        self.assertNotEqual(r["population_progress"], r["recapture_rate"])
        self.assertEqual(
            {v["factor"] for v in r["variation"]},
            {"Network", "Coder", "Observation", "Provider"},
        )
        self.assertTrue(all(v["n"] >= 11 for v in r["variation"]))
        self.assertTrue(any(q["kind"] == "Integrity" for q in r["queue"]))
        self.assertEqual(r["retrievals"], len({q["member"] for q in r["queue"]}))
        self.assertLessEqual(r["retrievals"], 12)
        self.assertTrue(
            any(q["kind"] == "Discovery" and not q["prior_years"] for q in r["queue"])
        )

    def test_link_discovery(self):
        m = self.task["member"]
        k = self.task["target"]
        original = digest(self.plan["members"])
        member = next(item for item in self.plan["members"] if item["key"] == m)
        self.assertNotIn(k, member["prior"] + member["current"])
        self.s["charts"] = [
            dict(
                id="X",
                claim="C",
                digest="D",
                state="Verified",
                author="1",
                coder="2",
                reviewer="3",
                service="2026-01-01",
                spans=[dict(category="Diagnosis")],
                decisions=["Supported"],
            )
        ]
        args = dict(
            id=self.plan["id"],
            member=m,
            product="Risk",
            target=k,
            span="1",
            chart="X",
            check="Matched",
            ticket="T",
        )
        with self.assertRaises(ValueError):
            iq.apply(
                self.s,
                "iq_link",
                dict(args, target="unrelated"),
                "coder",
                False,
                self.t,
                self.tenant,
            )
        iq.apply(self.s, "iq_link", args, "coder", False, self.t, self.tenant)
        link = self.s["iq_links"][0]["id"]
        self.risk("rq_assign", owner="@me", due=str(self.t))
        with self.assertRaises(ValueError):
            self.risk("rq_propose", result="Evidence confirmed", reference=link)
        iq.apply(
            self.s,
            "iq_decide",
            dict(id=link, decision="Accept evidence", ticket="T"),
            "audit",
            False,
            self.t,
            self.tenant,
        )
        self.risk("rq_propose", result="Evidence confirmed", reference=link)
        self.risk("rq_review", decision="Accept")
        self.act("pi_refer", task=self.task["id"], check="Authorized")
        self.act("pi_close", task=self.task["id"], decision="Reviewed")
        self.act("pi_simulate", blend="80", stress="-10")
        self.assertEqual(digest(self.plan["members"]), original)
        self.assertFalse(self.plan.get("runs"))
        self.s["charts"][0]["audit"] = {}
        self.assertEqual(
            next(
                v
                for v in rq.dashboard(self.s, self.tenant, self.t, False)[0]["tasks"]
                if v["id"] == self.task["id"]
            )["state"],
            "Held",
        )

    def test_optout(self):
        self.risk("rq_assign", owner="@me", due=str(self.t))
        self.risk("rq_propose", result="Unable to verify", reference="test")
        self.risk("rq_review", decision="Accept")
        self.plan["follow"].append(
            dict(key=self.task["member"], result="Do not contact")
        )
        with self.assertRaises(ValueError):
            self.act("pi_refer", task=self.task["id"], check="Authorized")

    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            pi.apply(
                {},
                "pi_demo",
                dict(ticket="test"),
                "user",
                True,
                self.t,
                self.tenant,
                [],
            )
        with self.assertRaises(ValueError):
            self.act("pi_simulate", blend="101", stress="0")
        with self.assertRaises(ValueError):
            self.act("pi_import", packet=json.dumps(data.demo()[1]))
        panel = rq.dashboard(self.s, self.tenant, self.t, True)[0]
        self.assertNotIn("intelligence", panel["details"])
        self.assertFalse(any("signal" in x for x in panel["tasks"]))
        with self.assertRaises(ValueError):
            engine.analyze(self.plan, dict(data.demo()[1], context={}))
        with self.assertRaises(ValueError):
            data.build(
                data.sample(3000, 11),
                data.sample(600, 11),
                data.sample(600, 12),
                data.CODES,
                2026,
            )

    def test_api_and_minimization(self):
        c = main.app.test_client()
        roles = ["admin"]
        with patch.object(main, "identity", return_value=(self.tenant, "qa", roles)):
            c.get("/api")
            payload = dict(rev=0, action="pi_demo", fields=dict(ticket="test"))
            headers = {"Idempotency-Key": uuid.uuid4().hex}
            res = c.post("/api", json=payload, headers=headers)
            self.assertEqual(res.status_code, 200)
            panel = res.json["suite"]["pathways"][0]
            q = panel["tasks"][0]
            body = dict(id=panel["id"], task=q["id"], rev=res.json["rev"])
            with patch.dict(os.environ, MEDOPS_MODELS="qwen,llama,ergo"), patch(
                "model_router.infer", return_value=dict(first="Review primary source")
            ) as mock:
                answer = c.post("/population-guide", json=body)
                self.assertEqual(answer.json["steps"][0], "Review primary source")
                self.assertNotIn(q["member"], str(mock.call_args_list))
                self.assertNotIn(q["target"], str(mock.call_args_list))
            self.assertEqual(
                c.post("/population-guide", json=dict(body, rev=-1)).status_code, 409
            )
            roles[:] = ["reader"]
            self.assertEqual(c.post("/population-guide", json=body).status_code, 403)
            self.assertEqual(
                c.post("/api", json=payload, headers=headers).status_code, 403
            )

    def test_signed_reference(self):
        private = Ed25519PrivateKey.generate()
        enc = lambda b: base64.b64encode(b).decode()

        def sign(obj):
            raw = json.dumps(obj).encode()
            return dict(payload=enc(raw), signature=enc(private.sign(raw)))

        plan, packet = data.demo()

        def rename(o):
            return json.loads(json.dumps(o).replace("SIM", "FIX"))

        plan, packet = rename(plan), rename(packet)
        packet.update(synthetic=False, cohort=digest(plan))
        s = dict(product_evidence=dict(Risk=dict(packet={})))
        population.apply(
            s, "plan_load", dict(packet=json.dumps(plan)), "loader", True, self.t
        )
        loaded = s["populations"][0]
        population.apply(
            s,
            "plan_review",
            dict(id=loaded["id"], ticket="check", check="Verified"),
            "qa",
            True,
            self.t,
        )
        doc = dict(
            kind="population-intelligence",
            tenant=self.tenant,
            issued=str(self.t),
            expires="2026-12-15",
            image="test",
            rights="test",
            approved=True,
            owner="owner",
            reviewer="other",
            validation_reference="ref",
            data=packet,
        )
        with patch.dict(
            os.environ,
            IMAGE="test",
            MEDOPS_IQ_AUTHORITY=enc(private.public_key().public_bytes_raw()),
        ), patch.object(
            iq,
            "verify",
            return_value=dict(
                product="Risk",
                qualification={"a": 1},
                evidence=dict(benchmark_rights="test"),
            ),
        ):
            args = dict(
                id=loaded["id"], ticket="validation", packet=json.dumps(sign(doc))
            )
            pi.apply(s, "pi_import", args, "ops", True, self.t, self.tenant, [])
            pi.check(s, loaded, self.tenant, self.t, True)
            for tenant, date in [
                ("other", self.t),
                (self.tenant, dt.date(2026, 12, 15)),
            ]:
                with self.assertRaises(ValueError):
                    pi.check(s, loaded, tenant, date, True)
