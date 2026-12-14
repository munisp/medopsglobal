import unittest, json, base64, os, time, tempfile, datetime as dt
from unittest.mock import patch, MagicMock
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from cryptography.hazmat.primitives import serialization as ser
import jwt, ehr_auth, priority_ehr as api, review_examples, outreach


def enc(data):
    return base64.b64encode(data).decode()


def response(code, raw):
    r = MagicMock(status_code=code)
    r.__enter__.return_value = r
    r.raw.read.return_value = raw
    r.iter_content.return_value = [raw]
    r.headers = {}
    return r


class Priority(unittest.TestCase):
    def setUp(self):
        ctx = patch.dict(os.environ, {"FHIR_TENANT": "a"}, clear=True)
        ctx.start()
        self.addCleanup(ctx.stop)

    def setup_route(self, vendor, expired=False):
        p = "FHIR_" + vendor.upper() + "_"
        key = ed25519.Ed25519PrivateKey.generate()
        conf = dict(
            URL="https://ehr.example/r4",
            TOKEN_URL="https://auth.example/token",
            CLIENT_ID="app",
            SCOPES="system/Patient.r",
            AUTH="basic",
            ENV="production",
        )
        if vendor in ("Epic", "ModMed"):
            self.rsa = rsa.generate_private_key(65537, 2048)
            conf.update(AUTH="private_key_jwt", KEY_ID="test", ALG="RS384")
            os.environ[p + "PRIVATE_KEY"] = self.rsa.private_bytes(
                ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()
            ).decode()
            if vendor == "ModMed":
                conf["GROUP"] = "demo"
        else:
            os.environ[p + "CLIENT_SECRET"] = "example"
        raw = json.dumps(
            dict(
                tenant="a",
                prefix=p,
                config=conf,
                start=int(time.time()) - 100,
                expires=int(time.time()) + (-1 if expired else 600),
                vendor="ref",
                customer="ref",
                uat="test",
            )
        ).encode()
        os.environ.update(
            {p + k: v for k, v in conf.items()},
            EHR_APPROVER_KEY=enc(key.public_key().public_bytes_raw()),
        )
        os.environ[p + "RELEASE"] = json.dumps(
            dict(payload=enc(raw), signature=enc(key.sign(raw)))
        )
        return p

    @patch("ehr_auth.requests.post")
    def test_auth(self, post):
        for name in ["Epic", "Oracle", "athenahealth"]:
            p = self.setup_route(name)
            post.return_value = response(
                200, b'{"access_token":"demo","token_type":"Bearer"}'
            )
            self.assertEqual(ehr_auth.token(p), "demo")
            kw = post.call_args.kwargs
            self.assertFalse(kw["allow_redirects"])
            if name == "Epic":
                self.assertEqual(
                    jwt.decode(
                        kw["data"]["client_assertion"],
                        self.rsa.public_key(),
                        algorithms=["RS384"],
                        audience="https://auth.example/token",
                    )["sub"],
                    "app",
                )
            else:
                self.assertEqual(kw["auth"], ("app", "example"))
            post.return_value = response(
                200, b'{"access_token":"demo","token_type":"Bearer","scope":"admin"}'
            )
            with self.assertRaises(ValueError):
                ehr_auth.token(p)
            os.environ[p + "URL"] = "https://wrong.example"
            self.assertFalse(ehr_auth.configured(p))
            self.assertFalse(ehr_auth.configured(self.setup_route(name, True)))
        self.assertFalse(api.ehr_network.routes("other"))

    @patch("priority_ehr.time.sleep")
    @patch("priority_ehr.requests.get")
    @patch("ehr_auth.requests.post")
    def test_export(self, post, get, sleep):
        p = self.setup_route("ModMed")
        post.return_value = response(
            200, b'{"access_token":"demo","token_type":"Bearer"}'
        )
        start = response(202, b"")
        start.headers["Content-Location"] = "/poll"
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "test"
            for url, count, code in [
                ("https://wrong.example/file", 1, 200),
                ("https://ehr.example/file", 1, 302),
                ("https://ehr.example/file", 2, 200),
                ("https://ehr.example/file", 1, 200),
            ]:
                manifest = dict(
                    output=[dict(url=url, type="Patient", count=count)],
                    requiresAccessToken=True,
                )
                get.side_effect = [
                    start,
                    response(200, json.dumps(manifest).encode()),
                    response(code, b'{"resourceType":"Patient","id":"test"}'),
                ]
                if "wrong" in url or count == 2 or code != 200:
                    with self.assertRaises(ValueError):
                        api.bulk(p, "demo", dest)
                    self.assertFalse(dest.exists())
                else:
                    self.assertEqual(api.bulk(p, "demo", dest)["counts"]["Patient"], 1)
                    self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        self.assertFalse(any("wrong" in call.args[0] for call in get.call_args_list))

    def test_files(self):
        os.environ.update(FHIR_WEBPT_SENDER="app", FHIR_WEBPT_FACILITY="site")
        msg = (
            "MSH|^~|app|site|||||ORU^R01|msg\rPID|||abc\rOBX|1|ED|doc||^Application^PDF^Base64^"
            + enc(b"%PDF-1.4\n%%EOF")
        )
        p = dict(vendor="WebPT", tenant="a", patient="abc", message=msg)
        self.assertTrue(api.check("a", p)["review_required"])
        with self.assertRaises(ValueError):
            api.check("a", dict(p, patient="other"))
        for v in ["Prompt", "Raintree"]:
            p = dict(
                review_examples.examples()["Migration"], vendor=v, source=v, tenant="a"
            )
            os.environ["FHIR_" + v.upper() + "_MAPPING"] = json.dumps(p["mapping"])
            self.assertFalse(api.check("a", p)["cutover"])
            with self.assertRaises(ValueError):
                api.check("a", dict(p, tenant="b"))
        self.assertEqual(len(api.readiness("a")), 7)

    def test_pilots(self):
        s = {}
        today = dt.date.today()
        for _ in range(2):
            outreach.apply(
                s,
                "lead_import",
                dict(
                    owner="team", packet=Path("docs/design-partners.json").read_text()
                ),
                "operator",
                today,
            )
        leads = s["leads"]
        self.assertEqual(len(leads), 5)
        self.assertEqual(
            outreach.design_partners(leads, today)["Health plan"]["active"], 0
        )
        for x in leads:
            x.update(
                stage="Pilot",
                deal={"ticket": "deal"},
                evidence=[
                    dict(
                        step=k,
                        reviewer="other",
                        expires=str(today + dt.timedelta(days=1)),
                    )
                    for k in outreach.CHECKS
                ],
            )
        self.assertEqual(
            outreach.design_partners(leads, today)["Practice"]["active"], 3
        )
        self.assertEqual(
            outreach.design_partners(leads, today + dt.timedelta(days=1))["Practice"][
                "active"
            ],
            0,
        )
