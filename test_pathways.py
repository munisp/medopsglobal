import datetime as dt, json, os, unittest, uuid
from pathlib import Path
from unittest.mock import patch
from test_intelligence import examples
from test_app import main
import pathways as rq, population, iq_bridge as iq, plan_pipeline
from cms_v28 import digest


class Pathways(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 12, 13)
        self.s = {}
        self.data = examples()["rq_import"]
        self.act("rq_import", packet=json.dumps(self.data))
        self.plan = self.s["populations"][0]
        self.assertFalse(self.view())
        population.apply(
            self.s,
            "plan_review",
            dict(id=self.plan["id"], ticket="source", check="Verified"),
            "qa",
            True,
            self.t,
        )

    def view(self):
        return {d["product"]: d for d in rq.dashboard(self.s, "tenant", self.t, False)}

    def act(self, op, area="Quality", actor="mgr", live=False, **fields):
        plan = self.s.get("populations", [{}])[0]
        p = dict(id=plan.get("id"), product=area, ticket=op, **fields)
        rq.apply(self.s, op, p, actor, live, self.t, "tenant")
        return p

    def task(self, op, area="Quality", **fields):
        return self.act(op, area, task=self.view()[area]["tasks"][0]["id"], **fields)

    def assign(self, area="Quality"):
        self.task("rq_assign", area, owner="operator", due=str(self.t))

    def confirm(self):
        run = self.plan["runs"][0]
        iq.apply(
            self.s,
            "iq_reconcile",
            dict(
                id=self.plan["id"],
                ticket="T",
                decision="Reconciled",
                check=run["digest"],
            ),
            "review",
            False,
            self.t,
            "tenant",
        )

    def test_quality(self):
        self.assign()
        with self.assertRaises(ValueError):
            self.act("rq_sign")
        obs = json.dumps(dict(id="late", event="CHECK", day="2025-05-01"))
        with self.assertRaises(ValueError):
            self.task("rq_propose", result="New observation", reference=obs, live=True)
        self.task(
            "rq_propose",
            result="New observation",
            reference=obs,
            actor="operator",
            live=True,
        )
        self.assertEqual(self.view()["Quality"]["details"]["current"][0]["met"], 1)
        with self.assertRaises(ValueError):
            self.task("rq_review", actor="operator", live=True, decision="Accept")
        self.task("rq_review", actor="qa", live=True, decision="Accept")
        q = self.view()["Quality"]
        self.assertEqual(q["details"]["current"][0]["met"], 2)
        self.assertEqual(q["tasks"][0]["trace"]["numerator"], ["late"])
        self.assertEqual(self.plan["members"][0]["measures"]["DEMO-Q"], "Gap")
        with self.assertRaises(ValueError):
            self.act("rq_sign", live=True)
        self.act("rq_sign")
        with self.assertRaises(ValueError):
            self.assign()
        p = self.act("rq_export")
        result = rq.download(self.s, p, "mgr", self.t, "tenant", False)
        sha = digest(result["report"])
        self.assertEqual(sha, result["approval"]["digest"])
        with self.assertRaises(ValueError):
            self.act("rq_receipt", check="other")
        self.act("rq_receipt", check=sha)
        self.act("rq_reopen")
        self.assertIn("receipt", self.plan["prior_signoffs"][0]["release"])
        with self.assertRaises(ValueError):
            self.act("rq_export")

    def test_observation(self):
        self.assign()
        for x in (
            dict(id="obs0", event="CHECK", day="2025-06-02"),
            dict(id="x", event="EXEMPT", day="2025-06-02"),
            dict(id="x", event="CHECK", day="2026-06-02"),
        ):
            with self.assertRaises(ValueError):
                self.task(
                    "rq_propose", result="New observation", reference=json.dumps(x)
                )
        self.task("rq_propose", result="No change", reference="study")
        self.task("rq_review", decision="Return")
        self.assertEqual(self.view()["Quality"]["tasks"][0]["state"], "Returned")
        self.assign()
        self.assertEqual(len(self.view()["Quality"]["tasks"][0]["history"]), 4)

    def test_risk(self):
        with self.assertRaises(ValueError):
            self.act("rq_sign", "Risk")
        self.confirm()
        self.assertEqual(self.view()["Risk"]["details"]["net_delta"], 180)
        self.assign("Risk")
        self.task("rq_propose", "Risk", result="Variance explained", reference="audit")
        self.task("rq_review", "Risk", decision="Accept")
        self.act("rq_sign", "Risk")
        self.act("rq_export", "Risk")
        self.plan["runs"][0]["results"][0]["delta"] += 1
        with self.assertRaises(ValueError):
            self.act("rq_export", "Risk")

    def test_import_rollback(self):
        tenant = uuid.uuid4().hex
        self.data["scores"]["cohort"] = "changed"
        with self.assertRaises(ValueError):
            main.change(
                tenant,
                "admin",
                "rq_import",
                dict(packet=json.dumps(self.data), ticket="t"),
            )
        self.assertFalse(main.change(tenant, "admin")[0].get("populations"))

    def test_permissions(self):
        with patch.object(
            main, "identity", return_value=("user", "reader", ["operator"])
        ):
            client = main.app.test_client()
            self.assertNotIn("pathways", client.get("/api").json["suite"])
            for op in rq.ACTIONS:
                r = client.post(
                    "/api",
                    headers={"Idempotency-Key": op},
                    json=dict(action=op, fields={}, rev=0),
                )
                self.assertEqual(r.status_code, 403)

    def test_suppression(self):
        population.apply(
            self.s,
            "plan_follow",
            dict(id=self.plan["id"], member="M1", ticket="a", result="Do not contact"),
            "operator",
            True,
            self.t,
        )
        self.assertTrue(self.view()["Quality"]["tasks"][0]["suppressed"])

    def test_live_import(self):
        with self.assertRaises((KeyError, ValueError)):
            rq.ingest(
                {},
                dict(packet=json.dumps(self.data), ticket="a"),
                "user",
                True,
                self.t,
                "tenant",
            )

    @unittest.skipUnless(os.getenv("CMS_ARCHIVE"), "CMS dependency")
    def test_all_scores(self):
        inputs = json.loads(Path("docs/plan-people.json").read_bytes())
        self.assertEqual(
            self.data,
            plan_pipeline.package(
                self.data["document"],
                Path(os.environ["CMS_ARCHIVE"]).read_bytes(),
                inputs,
            ),
        )

    def test_live_signed_release(self):
        import base64
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cms_v28 import ARCHIVE

        key = Ed25519PrivateKey.generate()

        def b64(raw):
            return base64.b64encode(raw).decode()

        def sign(obj):
            raw = json.dumps(obj).encode()
            return dict(payload=b64(raw), signature=b64(key.sign(raw)))

        image = "medops@sha256:" + "a" * 64
        with patch.dict(
            os.environ,
            MODE="deployed",
            IMAGE=image,
            MEDOPS_IQ_AUTHORITY=b64(key.public_key().public_bytes_raw()),
        ):
            self.s = {}
            run = self.data["scores"]
            run["attestation"] = sign(
                dict(tenant="tenant", kind="CMS-HCC-2026-T", digest=digest(run))
            )
            self.act(
                "rq_import", live=True, actor="loader", packet=json.dumps(self.data)
            )
            self.plan = self.s["populations"][0]
            population.apply(
                self.s,
                "plan_review",
                dict(id=self.plan["id"], ticket="T", check="Verified"),
                "qa",
                True,
                self.t,
            )
            for area in ("Risk", "Quality"):
                extra = (
                    dict(archive=ARCHIVE, scores=18)
                    if area == "Risk"
                    else dict(measures=1, versions=digest(self.plan["versions"]))
                )
                qualification = dict(
                    product=area,
                    actual=digest("a"),
                    reference=digest("b"),
                    matched=True,
                    cases=2,
                    **extra
                )
                manifest = dict(
                    tenant="tenant",
                    image=image,
                    product=area,
                    scope="test",
                    approved=True,
                    issued=str(self.t),
                    expires="2026-12-20",
                    qualification=qualification,
                    evidence={k: digest(k) for k in iq.SHARED + iq.PRODUCTS[area]},
                )
                iq.apply(
                    self.s,
                    "iq_release",
                    dict(packet=json.dumps(sign(manifest))),
                    "admin",
                    True,
                    self.t,
                    "tenant",
                )
            iq.apply(
                self.s,
                "iq_reconcile",
                dict(
                    id=self.plan["id"],
                    ticket="reconcile",
                    decision="Reconciled",
                    check=self.plan["runs"][0]["digest"],
                ),
                "actuary",
                True,
                self.t,
                "tenant",
            )
            for area in ("Risk", "Quality"):
                self.assign(area)
                self.task(
                    "rq_propose",
                    area,
                    actor="operator",
                    live=True,
                    result="No change",
                    reference="T",
                )
                self.task(
                    "rq_review", area, actor="reviewer", live=True, decision="Accept"
                )
                with self.assertRaises(ValueError):
                    self.act("rq_sign", area, actor="operator", live=True)
                self.act("rq_sign", area, actor="director", live=True)
                p = self.act("rq_export", area, live=True)
                artifact = rq.download(self.s, p, "mgr", self.t, "tenant", True)
                self.assertEqual(artifact["report"]["product"], area)
                if area == "Risk":
                    from test_regulatory import exercise

                    exercise(self, self.s, self.plan, artifact)
                elif os.getenv("IDSS_ARCHIVE"):
                    from test_regulatory import exercise

                    sandbox = {"product_evidence": self.s["product_evidence"]}
                    source = examples()["plan_load"]
                    source.update(period="2026", versions=self.plan["versions"])
                    for member in source["members"]:
                        member["measures"] = {"local": "Met"}
                    population.apply(
                        sandbox,
                        "plan_load",
                        dict(packet=json.dumps(source)),
                        "loader",
                        True,
                        self.t,
                    )
                    plan = sandbox["populations"][0]
                    params = dict(
                        id=plan["id"], ticket="Release", check="Verified", product=area
                    )
                    population.apply(sandbox, "plan_review", params, "qa", True, self.t)
                    for op, actor in [("rq_sign", "director"), ("rq_export", "mgr")]:
                        rq.apply(sandbox, op, params, actor, True, self.t, "tenant")
                    exercise(
                        self,
                        sandbox,
                        plan,
                        rq.download(sandbox, params, "mgr", self.t, "tenant", True),
                    )
                for tenant, day in [
                    ("different", self.t),
                    ("tenant", dt.date(2026, 12, 20)),
                ]:
                    with self.assertRaises(ValueError):
                        rq.download(self.s, p, "mgr", day, tenant, True)

    def test_chart_hold(self):
        chart = dict(id="chart", state="Verified", digest="source")
        self.s["charts"] = [chart]
        self.s["iq_links"] = [
            dict(
                id="link",
                chart="chart",
                stamp=iq.stamp(chart),
                product="Quality",
                member="M1",
                target="DEMO-Q",
                plan=self.plan["id"],
                decision="Accept evidence",
                source="source",
                span=1,
                reviewer="QA",
                reference="T",
            )
        ]
        self.assign()
        self.task("rq_propose", result="Evidence confirmed", reference="link")
        self.task("rq_review", decision="Accept")
        self.act("rq_sign")
        chart["audit"] = {"result": "Discrepancy"}
        self.assertEqual(self.view()["Quality"]["tasks"][0]["state"], "Held")
        with self.assertRaises(ValueError):
            self.act("rq_export")
