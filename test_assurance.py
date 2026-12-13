import os, sqlite3, base64, json, unittest, datetime as dt
from unittest.mock import patch
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import assurance, clinical_links, suite, exchange, x12, specialist
from test_app import main
import uuid


class Readiness(unittest.TestCase):
    def setUp(self):
        self.t = dt.date(2026, 1, 11)
        self.s = {"items": []}
        self.tenant = uuid.uuid4().hex
        self.rule = dict(
            start="2026-01-01",
            end="2026-02-01",
            version="1",
            source="schedule",
            payer="P",
            procedure="A",
            auth="Required",
            units="3",
            rate="200",
        )
        self.line = dict(
            name="1",
            procedure="A",
            units="1",
            paid="100",
            balance="0",
            other="0",
            responsibility="0",
            service="2026-01-01",
            payer="P",
            encounter="test",
        )

    def run_action(self, a, p):
        suite.apply(self.s, a, p, self.t, "author", self.tenant, True)

    def test_case(self):
        self.run_action("publish_rule", dict(self.rule, method="Case"))
        self.run_action(
            "audit_batch",
            dict(batch=json.dumps([self.line, dict(self.line, name="2", paid="50")])),
        )
        self.assertEqual([x["gap"] for x in self.s["audits"]], [5000, 0])
        with self.assertRaises(ValueError):
            self.run_action(
                "audit_batch", dict(batch=json.dumps([dict(self.line, name="new")]))
            )

    def test_percent_and_reduction(self):
        self.run_action("publish_rule", self.rule)
        self.run_action(
            "publish_rule",
            dict(
                self.rule,
                procedure="B",
                method="Percent",
                percent="7500",
                secondary="5000",
            ),
        )
        self.run_action(
            "audit_batch",
            dict(
                batch=json.dumps(
                    [
                        self.line,
                        dict(
                            self.line, name="2", procedure="B", charge="200", paid="0"
                        ),
                    ]
                )
            ),
        )
        self.assertEqual([x["expected"] for x in self.s["audits"]], [20000, 7500])
        self.run_action("publish_rule", dict(self.rule, version="2", rate="120"))
        self.assertTrue(
            all(
                x["stale"]
                for x in suite.dashboard(self.s, self.t, self.tenant)["audits"]
            )
        )
        self.run_action("audit_refresh", dict(id=self.s["audits"][1]["id"]))
        self.assertEqual([x["expected"] for x in self.s["audits"]], [12000, 15000])

    def test_prediction_window(self):
        r = dict(service="2026-01-12", risk=dict(score=80))
        self.s["screens"] = [r]
        assurance.forecast(self.s, r, self.t)
        r.update(outcome="Denied", decided="2026-01-12", risk=dict(score=20))
        assurance.forecast(self.s, r, self.t)
        self.assertEqual(assurance.report(self.s, self.t)["cases"], 0)
        report = assurance.report(self.s, dt.date(2026, 1, 12))
        self.assertEqual(report["brier"]["raw"], 0.04)
        self.assertEqual(report["recall"], 1)
        r["decided"] = "2026-01-11"
        self.assertEqual(assurance.report(self.s, self.t)["cases"], 0)

    def test_pause(self):
        with patch.object(main, "issuer", "test"):
            main.change(
                self.tenant,
                "owner",
                "dispatch_control",
                dict(mode="Pause", ticket="INC"),
            )
            with self.assertRaises(ValueError):
                main.change(
                    self.tenant,
                    "owner",
                    "dispatch_control",
                    dict(mode="Resume", ticket="INC"),
                )
            with main.db() as q:
                self.assertTrue(assurance.paused(q, self.tenant))
            main.change(
                self.tenant,
                "second",
                "dispatch_control",
                dict(mode="Resume", ticket="INC"),
            )
            with main.db() as q:
                self.assertFalse(assurance.paused(q, self.tenant))

    def test_peer_snapshot(self):
        key = Ed25519PrivateKey.generate()
        enc = lambda x: base64.b64encode(x).decode()

        def data(n):
            raw = json.dumps(
                dict(
                    audience=self.tenant,
                    metric="net_recovery_90d",
                    approved=True,
                    end="2026-01-01",
                    expires="2026-02-01",
                    specialty="Orthopedics",
                    organizations=8,
                    cases=n,
                    rate_bps=5230,
                )
            ).encode()
            return dict(
                packet=json.dumps(dict(payload=enc(raw), signature=enc(key.sign(raw))))
            )

        with patch.dict(
            os.environ, MEDOPS_PEER_KEY=enc(key.public_key().public_bytes_raw())
        ):
            with self.assertRaises(ValueError):
                assurance.import_peer(self.s, data(98), self.t, self.tenant)
            with self.assertRaises(ValueError):
                assurance.import_peer(self.s, data(112), self.t, "other")
            assurance.import_peer(self.s, data(112), self.t, self.tenant)
            self.assertEqual(assurance.report(self.s, self.t)["peer"][0]["cases"], 112)
            self.assertFalse(assurance.report(self.s, dt.date(2026, 2, 1))["peer"])

    def test_evidence(self):
        eob = dict(status="active", patient=dict(reference="Patient/A"))
        doc = dict(
            status="current",
            docStatus="final",
            subject=dict(reference="Patient/A"),
            content=[{"attachment": {"data": "do not retain"}}],
        )
        with patch("specialist.connections", return_value={"Epic": "FHIR_"}), patch(
            "clinical_links.capability", return_value="4.0.1"
        ), patch(
            "clinical_links.read",
            side_effect=[eob, doc, eob, dict(doc, subject=dict(reference="Patient/B"))],
        ):
            ev = clinical_links.evidence(self.tenant, "Epic", "id", "document")
            self.assertNotIn("retain", json.dumps(ev))
            with self.assertRaises(ValueError):
                clinical_links.evidence(self.tenant, "Epic", "id", "document")
        self.s["items"] = [
            dict(id="x", name="id", ehr="Epic", state="Review", proof="old")
        ]
        clinical_links.attach(self.s, dict(id="x", _external=ev), "author")
        self.assertNotIn("proof", self.s["items"][0])

    def test_278(self):
        def raw(out, member="A"):
            body = [
                ["BHT", "0007", "13" if out else "11"],
                ["HL", "1", "", "20"],
                ["NM1", "X3", "2", "P", "", "", "", "", "PI", "P"],
                ["NM1", "IL", "1", "NAME", "", "", "", "", "MI", member],
                ["TRN", "1" if out else "2", "CASE1"],
                ["SV1", "HC:TEST", "", "UN", "2"],
                ["DTP", "472", "D8", "20260111"],
            ]
            if not out:
                body.append(["HCR", "A1", "REF"])
            return x12.assemble(
                "278",
                "CL" if out else "UM",
                "UM" if out else "CL",
                1 if out else 2,
                body,
            )

        r = dict(
            id="s",
            name="CASE1",
            payer="P",
            procedure="TEST",
            service=str(self.t),
            units=2,
            decision="Unverified",
        )
        self.s["screens"] = [r]
        with patch.dict(
            os.environ,
            EDI_PAYER="P",
            EDI_TENANT=self.tenant,
            EDI_PROVIDER="partner",
            EDI_FILE_KEY=Fernet.generate_key().decode(),
        ):
            with main.db() as q:
                for uid, state, payload in [
                    ("a", "receipt", raw(True)),
                    ("b", "received", raw(False)),
                    ("c", "received", raw(False, "B")),
                ]:
                    q(
                        "INSERT INTO edi_files VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (
                            self.tenant,
                            uid,
                            uid,
                            "278",
                            state,
                            "worker",
                            exchange.route(),
                            exchange.seal(payload),
                            "",
                            1,
                        ),
                    )

                def match(inbound):
                    clinical_links.import_decision(
                        q,
                        self.tenant,
                        self.s,
                        dict(id="s", outbound="a", inbound=inbound),
                        "operator",
                        False,
                    )

                with self.assertRaises(ValueError):
                    match("c")
                match("b")
                self.assertEqual(r["decision"], "Review")
                self.assertEqual(r["proposed"]["reference"], "REF")
                with self.assertRaises(ValueError):
                    match("b")

    def test_pilot(self):
        import pilot_scorecard

        def sample(i):
            return dict(
                case_key=str(i),
                route="P1",
                arm="assisted" if i % 2 else "usual",
                assigned="2025-01-01",
                observed="2025-04-01",
                eligible_cents=10000,
                net_cents=8000 if i % 2 else 5000,
                labor_minutes=20,
                extra_cost_cents=100,
                duplicate=0,
                missed_deadline=0,
                unexplained_cents=0,
            )

        rows = [sample(i) for i in range(200)]
        result = pilot_scorecard.score(rows, self.t)
        self.assertEqual(result["decision"], "REVIEW ONLY")
        self.assertEqual(result["routes"]["P1"]["net_gain_cents"], 300000)
        rows[1]["missed_deadline"] = 1
        self.assertEqual(pilot_scorecard.score(rows, self.t)["decision"], "HOLD")
        with self.assertRaises(ValueError):
            pilot_scorecard.score(rows + rows, self.t)

    def test_dispatch_drill(self):
        from checks.dispatch_drill import drill

        result = drill(25)
        self.assertEqual(result["duplicate_posts"], 0)
        self.assertEqual(result["states"]["uncertain"], 5)
