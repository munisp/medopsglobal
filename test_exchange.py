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

SEG = [["HL","1","","20","1"],["NM1","PR","2","TEST","","","","","PI","ABC"],
       ["TRN","1","TRACE"],["EQ","30"]]


class Exchange(unittest.TestCase):
    def setUp(self):
        cfg = patch.dict(os.environ,dict(EDI_TENANT="a",EDI_PROVIDER="stedi",
            EDI_ENABLED="1",EDI_PAYER="ABC",EDI_SENDER="CLINIC",EDI_RECEIVER="HUB",
            EDI_USAGE="T",EDI_KEY="fake",EDI_GUIDES="270",EDI_ENROLLMENT="TEST",
            EDI_VALIDATOR="https://validator.invalid",EDI_VALIDATOR_KEY="fake",
            EDI_FILE_KEY=Fernet.generate_key().decode()))
        cfg.start()
        self.addCleanup(cfg.stop)
        self.raw = assemble("270","CLINIC","HUB",12,SEG)
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.user = "first"
        self.tenant = "a"
        app = Flask(__name__)
        app.testing = True
        with self.db() as q:
            e.init(q)
        e.install(app,self.db,lambda:(self.tenant,self.user,["edi_operator","edi_reviewer"]),
                  Mock(valid=Mock(return_value=True)),True)
        self.client = app.test_client()

    @contextmanager
    def db(self):
        with self.conn:
            yield self.conn.execute

    def test_profiles(self):
        for k,(_,_,_,minimum) in GUIDES.items():
            with self.subTest(k=k):
                rows = [[s.split("|")[0],"1"] for s in minimum.split()]
                self.assertEqual(parse(assemble(k,"AA","BB",1,rows))[1][0][0],k)

    def test_envelope(self):
        for a,b in [("SE*6","SE*5"),("GE*1","GE*2"),("IEA*1","IEA*0"),
                    ("ST*270","ST*276"),("SE*6*0001","SE*6*0002")]:
            with self.assertRaises(ValueError):
                parse(self.raw.replace(a,b))

    def test_code_edits(self):
        self.assertTrue(npi("1234567893"))
        self.assertFalse(npi("1234567890"))
        rows = [SEG[1],["NM1","85","2","TEST","","","","","XX","1234567893"],
                ["CLM","A","10","","","11:B:1"],["HI","ABK:TEST"],
                ["SV1","HC:FAKE","10","UN","1","","","1"],["DTP","472","D8","20260101"]]
        codes = {k:[(date(2026,1,1),date(2026,1,1),1)] for k in
                 [("DX","TEST"),("POS","11"),("PROC","FAKE")]}
        self.assertEqual(audit("837P",rows,":",codes,"ABC"),[])
        rows[-2][4]="2"
        self.assertIn("Exceeds unit limit",audit("837P",rows,":",codes,"ABC"))
        rows[-1][-1]="20260102"
        self.assertTrue(audit("837P",rows,":",codes,"ABC"))

    def stage(self):
        res = self.client.post("/edi",json=dict(action="stage",x12=self.raw))
        self.assertEqual(res.status_code,200)
        return res.json["id"]

    def queue(self):
        uid = self.stage()
        self.user="second"
        self.assertEqual(self.client.post("/edi",json=dict(action="approve",id=uid)).status_code,200)
        return uid

    def test_controls(self):
        uid = self.stage()
        self.assertNotIn("TRACE",self.conn.execute("SELECT payload FROM edi_files").fetchone()[0])
        self.assertEqual(self.client.post("/edi",json=dict(action="stage",x12=self.raw)).status_code,422)
        self.assertEqual(self.client.post("/edi",json=dict(action="approve",id=uid)).status_code,422)
        self.tenant="b"
        self.assertEqual(self.client.get("/edi").status_code,403)

    def test_wrong_payer(self):
        with self.assertRaises(ValueError):
            e.inspect(self.raw.replace("ABC","DEF"),True)

    def proof(self):
        return dict(valid=True,sha256=e.sha(self.raw),kind="270",payer="ABC",ruleset="test")

    @patch("exchange.post")
    def test_timeout(self,post):
        self.queue()
        post.side_effect=[self.proof(),TimeoutError()]
        e.work(self.db)
        e.work(self.db)
        self.assertEqual(post.call_count,2)
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"],"uncertain")

    @patch("exchange.post")
    def test_validator_denied(self,post):
        self.queue()
        post.return_value={"valid":False}
        e.work(self.db)
        self.assertEqual(post.call_count,1)
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"],"blocked")

    @patch("exchange.post")
    def test_stedi(self,post):
        self.queue()
        reply = assemble("271","HUB","CLINIC",2,SEG[:3]+[["EB","1"]])
        post.side_effect=[self.proof(),dict(x12=reply,tradingPartnerServiceId="ABC")]
        e.work(self.db)
        self.assertEqual(post.call_args.args[0],e.BASE+e.PATHS["270"])
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"],"response")

    def test_catalog(self):
        import tempfile,json
        from pathlib import Path
        from catalog_build import build
        from coding import catalog
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = "00001 A00     0 category\n00002 A001    1 synthetic\n"
            (root/"input").write_text(data)
            source = dict(file="input",sha256=e.sha(data),system="DX",count=1,
                          start="2026-01-01",end="2026-12-31")
            manifest = root/"manifest"
            manifest.write_text(json.dumps([source]))
            output = root/"catalog.csv"
            digest = build(manifest,output)
            self.assertEqual(list(catalog(output,digest)),[("DX","A001")])
            with self.assertRaises(ValueError):
                catalog(output,"wrong")
            manifest.write_text(json.dumps([source,source]))
            with self.assertRaises(ValueError):
                build(manifest,root/"overlap")

    @patch("exchange.post")
    def test_partner(self,post):
        os.environ.update(EDI_PROVIDER="partner",EDI_URL="https://example.invalid/transactions")
        uid = self.queue()
        post.side_effect=[self.proof(),dict(id=uid,payer="ABC",receipt="demo")]
        e.work(self.db)
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"],"receipt")

    @patch("exchange.post")
    def test_pin(self,post):
        self.queue()
        os.environ["EDI_PAYER"]="different"
        e.work(self.db)
        post.assert_not_called()
        self.assertEqual(self.client.get("/edi").json["files"][0]["state"],"blocked")
