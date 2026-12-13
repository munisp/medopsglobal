import os
import unittest
import sqlite3
from unittest.mock import patch, Mock
from contextlib import contextmanager
from flask import Flask
from cryptography.fernet import Fernet
import exchange as e
from x12 import parse, assemble, GUIDES
from coding import audit, npi
from datetime import date

SEG = [
    ["HL", "1", "", "20", "1"],
    ["NM1", "PR", "2", "TEST", "", "", "", "", "PI", "ABC"],
    ["TRN", "1", "TRACE"],
    ["EQ", "30"],
]


class Exchange(unittest.TestCase):
    def setUp(self):
        cfg = patch.dict(
            os.environ,
            dict(
                EDI_TENANT="a",
                EDI_PROVIDER="stedi",
                EDI_ENABLED="1",
                EDI_PAYER="ABC",
                EDI_SENDER="CLINIC",
                EDI_RECEIVER="HUB",
                EDI_USAGE="T",
                EDI_KEY="fake",
                EDI_GUIDES="270",
                EDI_ENROLLMENT="TEST",
                EDI_VALIDATOR="https://validator.invalid",
                EDI_VALIDATOR_KEY="fake",
                EDI_FILE_KEY=Fernet.generate_key().decode(),
            ),
        )
        cfg.start()
        self.addCleanup(cfg.stop)
        self.raw = assemble("270", "CLINIC", "HUB", 12, SEG)
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.user = "first"
        self.tenant = "a"
        app = Flask(__name__)
        app.testing = True
        with self.db() as q:
            e.init(q)
        e.install(
            app,
            self.db,
            lambda: (self.tenant, self.user, ["edi_operator", "edi_reviewer"]),
            Mock(valid=Mock(return_value=True)),
            True,
        )
        self.client = app.test_client()

    @contextmanager
    def db(self):
        with self.conn:
            yield self.conn.execute

    def test_profiles(self):
        for k, (_, _, _, minimum) in GUIDES.items():
            with self.subTest(k=k):
                rows = [[s.split("|")[0], "1"] for s in minimum.split()]
                self.assertEqual(parse(assemble(k, "AA", "BB", 1, rows))[1][0][0], k)

    def test_envelope(self):
        for a, b in [
            ("SE*6", "SE*5"),
            ("GE*1", "GE*2"),
            ("IEA*1", "IEA*0"),
            ("ST*270", "ST*276"),
            ("SE*6*0001", "SE*6*0002"),
        ]:
            with self.assertRaises(ValueError):
                parse(self.raw.replace(a, b))

    def test_code_edits(self):
        self.assertTrue(npi("1234567893"))
        self.assertFalse(npi("1234567890"))
        rows = [
            SEG[1],
            ["NM1", "85", "2", "TEST", "", "", "", "", "XX", "1234567893"],
            ["CLM", "A", "10", "", "", "11:B:1"],
            ["HI", "ABK:TEST"],
            ["SV1", "HC:FAKE", "10", "UN", "1", "", "", "1"],
            ["DTP", "472", "D8", "20260101"],
        ]
        codes = {
            k: [(date(2026, 1, 1), date(2026, 1, 1), 1)]
            for k in [("DX", "TEST"), ("POS", "11"), ("PROC", "FAKE")]
        }
        self.assertEqual(audit("837P", rows, ":", codes, "ABC"), [])
        rows[-2][4] = "2"
        self.assertIn("Exceeds unit limit", audit("837P", rows, ":", codes, "ABC"))
        rows[-1][-1] = "20260102"
        self.assertTrue(audit("837P", rows, ":", codes, "ABC"))

    def stage(self):
        res = self.client.post("/edi", json=dict(action="stage", x12=self.raw))
        self.assertEqual(res.status_code, 200)
        return res.json["id"]

    def queue(self):
        uid = self.stage()
        self.user = "second"
        self.assertEqual(
            self.client.post("/edi", json=dict(action="approve", id=uid)).status_code,
            200,
        )
        return uid

    def test_controls(self):
        uid = self.stage()
        self.assertNotIn(
            "TRACE", self.conn.execute("SELECT payload FROM edi_files").fetchone()[0]
        )
        self.assertEqual(
            self.client.post(
                "/edi", json=dict(action="stage", x12=self.raw)
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/edi", json=dict(action="approve", id=uid)).status_code,
            422,
        )
        self.tenant = "b"
        self.assertEqual(self.client.get("/edi").status_code, 403)

    def test_wrong_payer(self):
        with self.assertRaises(ValueError):
            e.inspect(self.raw.replace("ABC", "DEF"), True)

    def proof(self):
        return dict(
            valid=True, sha256=e.sha(self.raw), kind="270", payer="ABC", ruleset="test"
        )

    @patch("exchange.post")
    def test_timeout(self, post):
        self.queue()
        post.side_effect = [self.proof(), TimeoutError()]
        e.work(self.db)
        e.work(self.db)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"], "uncertain")

    @patch("exchange.post")
    def test_validator_denied(self, post):
        self.queue()
        post.return_value = {"valid": False}
        e.work(self.db)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"], "blocked")

    @patch("exchange.post")
    def test_stedi(self, post):
        self.queue()
        reply = assemble("271", "HUB", "CLINIC", 2, SEG[:3] + [["EB", "1"]])
        post.side_effect = [
            self.proof(),
            dict(x12=reply, tradingPartnerServiceId="ABC"),
        ]
        e.work(self.db)
        self.assertEqual(post.call_args.args[0], e.BASE + e.PATHS["270"])
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"], "response")

    def test_catalog(self):
        import tempfile, json
        from pathlib import Path
        from catalog_build import build
        from coding import catalog

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = "00001 A00     0 category\n00002 A001    1 synthetic\n"
            (root / "input").write_text(data)
            source = dict(
                file="input",
                sha256=e.sha(data),
                system="DX",
                count=1,
                start="2026-01-01",
                end="2026-12-31",
            )
            manifest = root / "manifest"
            manifest.write_text(json.dumps([source]))
            output = root / "catalog.csv"
            digest = build(manifest, output)
            self.assertEqual(list(catalog(output, digest)), [("DX", "A001")])
            with self.assertRaises(ValueError):
                catalog(output, "wrong")
            manifest.write_text(json.dumps([source, source]))
            with self.assertRaises(ValueError):
                build(manifest, root / "overlap")

    @patch("exchange.post")
    def test_partner(self, post):
        os.environ.update(
            EDI_PROVIDER="partner", EDI_URL="https://example.invalid/transactions"
        )
        uid = self.queue()
        post.side_effect = [self.proof(), dict(id=uid, payer="ABC", receipt="demo")]
        e.work(self.db)
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"], "receipt")

    @patch("exchange.post")
    def test_pin(self, post):
        self.queue()
        os.environ["EDI_PAYER"] = "different"
        e.work(self.db)
        post.assert_not_called()
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"], "blocked")

    def test_inbox_replay_and_link(self):
        os.environ["EDI_PARTNERSHIP"] = "test"
        import json, uuid
        import edi_inbox

        uid = self.queue()
        with self.db() as q:
            q("UPDATE edi_files SET state='receipt'")
        os.environ.update(
            EDI_POLL="1", EDI_START="2026-01-01T00:00:00Z", EDI_PARTNERSHIP="test"
        )
        data = dict(
            items=[
                dict(
                    direction="INBOUND",
                    partnership=dict(partnershipId="test"),
                    mode="test",
                    status="succeeded",
                    fileExecutionId=str(uuid.uuid4()),
                )
            ],
            nextPageToken="opaque",
        )
        raw = assemble("271", "HUB", "CLINIC", 77, SEG[:3] + [["EB", "1"]])
        page = json.dumps(data).encode()
        with patch("edi_inbox.fetch", side_effect=[page, raw.encode(), page]) as get:
            edi_inbox.poll(self.db)
            edi_inbox.poll(self.db)
            self.assertEqual(get.call_args.args[1]["pageToken"], "opaque")
        rows = self.client.get("/edi").json["files"]
        self.assertEqual(len(rows), 2)
        inbound = next(r["id"] for r in rows if r["kind"] == "271")
        info = self.client.post("/edi", json=dict(action="download", id=inbound)).json
        self.assertEqual(info["links"]["matched"], [uid])

    def test_poll_no_advance(self):
        import edi_inbox

        os.environ.update(
            EDI_POLL="1", EDI_START="2026-01-01T00:00:00Z", EDI_PARTNERSHIP="test"
        )
        with patch("edi_inbox.fetch", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                edi_inbox.poll(self.db)
        self.assertEqual(
            self.conn.execute("SELECT token FROM edi_cursor").fetchone()[0], ""
        )

    def test_redirect(self):
        from unittest.mock import MagicMock
        import edi_inbox

        os.environ["EDI_DOWNLOAD_HOSTS"] = "files.example.org"
        a, b = MagicMock(), MagicMock()
        for r in (a, b):
            r.__enter__.return_value = r
        a.status_code = 302
        b.status_code = 200
        b.iter_content.return_value = [b"answer"]
        a.headers = {"Location": "https://files.example.org/download"}
        with patch("edi_inbox.requests.get", side_effect=[a, b]) as get:
            self.assertEqual(edi_inbox.fetch("/executions/id/input"), b"answer")
            self.assertNotIn("headers", get.call_args.kwargs)
        a.headers = {"Location": "https://other.invalid/download"}
        with patch("edi_inbox.requests.get", return_value=a) as get:
            with self.assertRaises(ValueError):
                edi_inbox.fetch("/executions/id/input")
            self.assertEqual(get.call_count, 1)

    def test_bank(self):
        import edi_links

        body = [
            ["BPR", "I", "75", "C", "ACH"],
            ["TRN", "1", "EFT1", "ORG"],
            ["CLP", "CL1", "1", "100", "80"],
            ["CAS", "CO", "45", "20"],
            ["PLB", "PR", "20261231", "WO:R", "5"],
        ]
        raw = assemble("835", "HUB", "CLINIC", 42, body)
        with patch("exchange.guide_check", return_value=True):
            uid = self.client.post("/edi", json=dict(action="receive", x12=raw)).json[
                "id"
            ]
        data = dict(
            action="match_bank",
            id=uid,
            deposit="BANK1",
            origin="ORG",
            trace="EFT1",
            amount="7500",
        )
        self.assertEqual(self.client.post("/edi", json=data).status_code, 422)
        self.user = "second"
        self.assertEqual(
            self.client.post("/edi", json=dict(data, amount="7000")).status_code, 422
        )
        self.assertEqual(
            self.client.post("/edi", json=data).json["provider_adjustments"], 500
        )
        self.assertEqual(self.client.post("/edi", json=data).status_code, 422)
        self.assertIn(
            "claim imbalance",
            edi_links.statement(raw.replace("45*20", "45*12"))[0]["exceptions"],
        )
        self.assertIn(
            "payment imbalance",
            edi_links.statement(raw.replace("I*75", "I*60"))[0]["exceptions"],
        )

    def test_signed_approval(self):
        import base64, json, tempfile, edi_release
        from pathlib import Path
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        key = Ed25519PrivateKey.generate()
        enc = lambda b: base64.b64encode(b).decode()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "catalog"
            data = "system,code,start,end,max_units\nDX,FAKE,2026-01-01,2026-12-31,\n"
            path.write_text(data)
            os.environ.update(
                EDI_PARTNERSHIP="pilot",
                EDI_STEDI_ID="TESTX",
                EDI_BILLING_NPI="1234567893",
                EDI_POLL="1",
                EDI_DOWNLOAD_HOSTS="files.example.org",
                EDI_START="2026-01-01T00:00:00Z",
                EDI_AUTHORITY=enc(key.public_key().public_bytes_raw()),
                EDI_RULESET="r1",
                EDI_USAGE="P",
                EDI_LIVE="authorized",
                IMAGE="repo@sha256:" + "b" * 64,
                EDI_CATALOG=str(path),
                EDI_CATALOG_SHA=e.sha(data),
                AUTOMATION_TENANT="a",
                PUBLIC_URL="https://example.org",
            )
            import certification

            permit = json.dumps(
                dict(
                    route=e.route(),
                    image=os.environ["IMAGE"],
                    target=os.environ["PUBLIC_URL"],
                    ruleset="r1",
                    owner="a",
                    reviewer="b",
                    issued="2026-01-01",
                    expires="2026-02-01",
                    evidence={x: "a" * 64 for x in edi_release.GATES},
                    payer_matrix={
                        k: dict(
                            tested="2026-01-01",
                            expires="2026-02-01",
                            artifacts={x: e.sha(k + x) for x in cases},
                        )
                        for k, cases in certification.matrix().items()
                    },
                )
            ).encode()
            os.environ.update(
                EDI_PERMIT=enc(permit), EDI_SIGNATURE=enc(key.sign(permit))
            )
            edi_release.verify(e.route(), date(2026, 1, 5))
            with self.assertRaises(ValueError):
                edi_release.verify(e.route(), date(2026, 2, 1))
            with self.assertRaises(ValueError):
                edi_release.verify("different", date(2026, 1, 5))
            os.environ["EDI_SIGNATURE"] = enc(key.sign(b"other"))
            with self.assertRaises(ValueError):
                edi_release.verify(e.route(), date(2026, 1, 5))

    def test_ncci_policy(self):
        rows = [
            SEG[1],
            ["NM1", "85", "2", "TEST", "", "", "", "", "XX", "1234567893"],
            ["CLM", "A", "20", "", "", "11:B:1"],
            ["HI", "ABK:TEST"],
        ]
        for proc in ("FAKE", "ALT"):
            rows.extend(
                [
                    ["SV1", "HC:" + proc, "10", "UN", "2", "", "", "1"],
                    ["DTP", "472", "D8", "20260101"],
                ]
            )
        codes = {
            k: [(date(2026, 1, 1), date(2026, 1, 1), 1)]
            for k in [("PTP0", "ALT/FAKE"), ("MUE", "ALT"), ("DX_REQUIRED", "ABC/FAKE")]
        }
        errors = audit("837P", rows, ":", codes, "ABC")
        self.assertIn("Prohibited procedure pair", errors)
        self.assertIn("Diagnosis coverage review", errors)
        self.assertIn("Exceeds unit limit", errors)

    @patch("exchange.guide_check", return_value=True)
    def test_signed_bank_replay(self, _):
        self.signed_bank(True)

    @patch("exchange.guide_check", return_value=True)
    def test_era_first(self, _):
        self.signed_bank(False)

    def signed_bank(self, bank_first):
        import base64, json
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        key = Ed25519PrivateKey.generate()
        enc = lambda b: base64.b64encode(b).decode()
        os.environ["EDI_BANK_PUBLIC"] = enc(key.public_key().public_bytes_raw())

        def batch(deposit="BANK1", amount=8000):
            raw = json.dumps(
                dict(
                    tenant="a",
                    payer="ABC",
                    usage="T",
                    receiver="CLINIC",
                    currency="USD",
                    status="settled",
                    credits=[
                        dict(deposit=deposit, cents=amount, trace="EFT1", origin="ORG")
                    ],
                )
            ).encode()
            return dict(
                action="bank_batch", payload=enc(raw), signature=enc(key.sign(raw))
            )

        def send(data):
            return self.client.post("/edi", json=data)

        def state():
            return self.client.get("/edi").json

        self.assertEqual(send(dict(batch(), signature=enc(b"bad"))).status_code, 422)
        if bank_first:
            self.assertEqual(send(batch()).json["inserted"], 1)
            self.assertEqual(state()["credits"], {"waiting": 1})
        raw = assemble(
            "835",
            "HUB",
            "CLINIC",
            44,
            [
                ["BPR", "I", "80", "C", "ACH"],
                ["TRN", "1", "EFT1", "ORG"],
                ["CLP", "CL1", "1", "100", "80"],
                ["CAS", "CO", "45", "20"],
            ],
        )
        uid = send(dict(action="receive", x12=raw)).json["id"]
        if not bank_first:
            self.assertEqual(state()["files"][0]["bank"], "waiting")
            self.assertEqual(send(batch()).json["inserted"], 1)
        self.assertEqual(send(batch()).json["inserted"], 0)
        self.assertEqual(state()["files"][0]["bank"], "matched")
        self.assertEqual(send(batch(amount=8100)).status_code, 422)
        self.user = "reviewer"
        self.assertEqual(send(dict(action="match_bank", id=uid)).status_code, 422)
        self.assertEqual(send(batch("BANK2")).status_code, 200)
        self.assertEqual(state()["files"][0]["bank"], "review")
        self.assertEqual(state()["credits"], {"review": 2})
