import base64, tempfile, json, unittest, os
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import filing, idss, regulatory as reg
from cms_v28 import digest
import x12


def encounter(kind="837P", usage="T"):
    data = """BHT*0019*00*CASE1*20260101*1230*CH
NM1*41*2*TEST ORG*****46*SENDER
PER*IC*DEMO*TE*5555555555
NM1*40*2*TEST GATEWAY*****46*RECEIVER
HL*1**20*1
NM1*85*2*TEST PROVIDER*****XX*1234567893
N3*1 EXAMPLE ST
N4*BALTIMORE*MD*212010001
REF*EI*123456789
HL*2*1*22*0
SBR*P*18*******MB
NM1*IL*1*TEST*DEMO****MI*XX001
N3*2 SAMPLE ST
N4*BALTIMORE*MD*212010002
DMG*D8*19500101*M
NM1*PR*2*DEMO PLAN*****PI*ABC
CLM*T001*100***11:B:1*Y*A*Y*Y
HI*ABK:M25561
LX*1
SV1*HC:97110*100*UN*1***1
DTP*472*D8*20260101"""
    if kind == "837I":
        data = (
            data.replace("11:B:1*Y*A*Y*Y", "13:A:1**A*Y*Y")
            .replace("HI*", "DTP*434*RD8*20260101-20260101\nCL1*1*1*01\nHI*")
            .replace("SV1*HC:97110*100*UN*1***1", "SV2*0420*HC:97110*100*UN*1")
        )
    return x12.assemble(
        kind, "SENDER", "RECEIVER", 12, [r.split("*") for r in data.splitlines()], usage
    )


def b64(b):
    return base64.b64encode(b).decode()


def signed(key, obj):
    raw = json.dumps(obj).encode()
    return json.dumps(dict(payload=b64(raw), signature=b64(key.sign(raw))))


def exercise(case, state, plan, export):
    area = export["report"]["product"]
    route = "IDSS" if area == "Quality" else "TIBCO"
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        MODE="deployed",
        AUTOMATION_TENANT="tenant",
        MEDOPS_PILOT="",
        MEDOPS_FILING_ROOT=folder,
        MEDOPS_FILING_LIVE="",
        MEDOPS_FILING_ROUTES=route,
    ):
        root = Path(folder)
        for name in ["staging", "journal", "receipts", "evidence", route]:
            (root / name).mkdir()

        def save(name, raw):
            h = filing.sha(raw)
            (root / name / h).write_bytes(raw)
            return h

        issuer, receiver = [Ed25519PrivateKey.generate() for _ in range(2)]
        for label, key in [("FILING", issuer), ("RECEIPT", receiver)]:
            os.environ["MEDOPS_" + label + "_AUTHORITY"] = b64(
                key.public_key().public_bytes_raw()
            )
        profile = dict(
            tenant="tenant",
            image=os.environ["IMAGE"],
            period=plan["period"],
            cohort=plan["fingerprint"],
            sender="SENDER",
            receiver="RECEIVER",
            route="TIBCO",
            usage="P",
            filename="TEST.837",
            issued=str(case.t),
            expires="2026-12-20",
            checks={k: save("evidence", k.encode()) for k in reg.CHECKS["Risk"]},
        )
        source = encounter(usage="P").encode()
        archive = None
        if area == "Quality":
            archive = Path(os.environ["IDSS_ARCHIVE"]).read_bytes()
            save("staging", archive)
            results = idss.worksheet(archive, "Medicare", ["ACP"])
            results["metadata"].update(
                {k: "" for k, v in results["metadata"].items() if v is None}
            )
            results["metadata"].update(SubmissionId=1, OrganizationId=1)
            g = results["measures"]["ACP"]
            if "version" in g:
                g["version"] = "00000000-0000-4000-8000-000000000001"
            for k in g.get("metadata", {}):
                g["metadata"][k] = ""
            row = g["rows"][0]
            for k in row["data"]:
                row["data"][k] = 0
            n = len(plan["members"])
            row["data"].update(Denominator=n, NumeratorByAdmin=n, InitialPopulation=n)
            source = json.dumps(results).encode()
            checks = {
                k: save(
                    "evidence",
                    json.dumps("measure_rights" if k == "license" else k).encode(),
                )
                for k in reg.CHECKS[area]
            }
            profile.update(
                route=route,
                line="Medicare",
                filename="test.xml",
                organization="1",
                submission="1",
                checks=checks,
                crosswalk=[
                    dict(
                        code="ACP",
                        measure="local",
                        metric=row["metric"],
                        strata={},
                        fields=dict(eligible="Denominator", met="NumeratorByAdmin"),
                    )
                ],
            )
        m, wire = filing.prepare(export, profile, source, archive)
        os.environ["MEDOPS_FILING_PROFILES"] = save(
            "staging",
            json.dumps(profile, sort_keys=True, separators=(",", ":")).encode(),
        )
        save("staging", source)
        save("staging", wire)

        def act(op, actor="preparer", **kw):
            reg.apply(
                state,
                "reg_" + op,
                dict(id=plan["id"], ticket="T", product=area, filing=digest(m), **kw),
                actor,
                True,
                case.t,
                "tenant",
            )

        with case.assertRaises(ValueError):
            act("stage", packet=signed(receiver, m))
        act("stage", packet=signed(issuer, m))
        row = plan["filings"][0]
        with case.assertRaises(ValueError):
            act("approve")
        act("approve", "reviewer")

        def publish():
            act("publish", "reviewer", check=m["payload"])

        with case.assertRaises(ValueError):
            publish()
        os.environ["MEDOPS_FILING_LIVE"] = "authorized"
        (root / "staging" / m["payload"]).write_bytes(b"changed")
        with case.assertRaises(ValueError):
            publish()
        save("staging", wire)
        publish()
        case.assertEqual((root / route / m["filename"]).read_bytes(), wire)
        (root / route / m["filename"]).unlink()
        with case.assertRaises(ValueError):
            reg.deliver(m)

        def receipt(stage, result="Accepted"):
            r = dict(
                kind="MedOps-response-1",
                tenant="tenant",
                filing=digest(m),
                payload=m["payload"],
                control=m["control"],
                day=str(case.t),
                stage=stage,
                result=result,
                evidence=save("receipts", stage.encode()),
                reference="ref",
            )
            act("response", packet=signed(receiver, r))

        with case.assertRaises(ValueError):
            receipt("MAO-002")
        if area == "Quality":
            receipt("IDSS import")
            case.assertEqual(row["state"], "IDSS import")
            receipt("IDSS submission", "Rejected")
            case.assertEqual(row["state"], "Rejected")
            return
        receipt("TA1")
        receipt("999")
        receipt("277CA")
        case.assertEqual(row["state"], "277CA")
        receipt("MAO-002")
        case.assertEqual(row["state"], "Accepted")
        with case.assertRaises(ValueError):
            receipt("MAO-002")
        case.assertNotIn("attestation", reg.visible(plan, "Risk")[0]["history"][-1])


class Formats(unittest.TestCase):
    def test_encounters(self):
        for kind in ("837P", "837I"):
            raw = encounter(kind).encode()
            p = dict(
                sender="SENDER", receiver="RECEIVER", usage="T", route="ConnectDirect"
            )
            wire, m = filing.encounter(raw, p)
            self.assertEqual(m["format"], kind)
            self.assertTrue(all(len(x) == 80 for x in wire.splitlines()))
            self.assertEqual(b"".join(wire.splitlines()).rstrip(), raw)
            for bad in (dict(usage="P"), dict(sender="OTHER")):
                with self.assertRaises(ValueError):
                    filing.encounter(raw, p | bad)

    def test_crosswalk(self):
        details = dict(
            current=[dict(measure="local", eligible=3, met=2, gaps=1, excluded=0)]
        )
        row = dict(metric="total", strata={})
        mappings = [
            dict(
                **row,
                code="external",
                measure="local",
                fields=dict(eligible="denominator")
            )
        ]
        results = dict(
            measures=dict(external=dict(rows=[dict(**row, data=dict(denominator=3))]))
        )
        filing.check_totals(details, results, mappings)
        details["current"][0]["eligible"] = 4
        with self.assertRaises(ValueError):
            filing.check_totals(details, results, mappings)
        with self.assertRaises(ValueError):
            filing.check_totals(details, results, [])
        with self.assertRaises(ValueError):
            idss.worksheet(b"wrong", "Medicare")

    @unittest.skipUnless(os.getenv("IDSS_ARCHIVE"), "Supply official MY 2026 package")
    def test_schemas(self):
        z = Path(os.environ["IDSS_ARCHIVE"]).read_bytes()
        for line in idss.LINES:
            w = idss.worksheet(z, line)
            for k, v in w["metadata"].items():
                if v is None:
                    w["metadata"][k] = ""
            w["metadata"].update(SubmissionId=1, OrganizationId=1)
            for m in w["measures"].values():
                if "version" in m:
                    m["version"] = "00000000-0000-4000-8000-000000000001"
                for k in m.get("metadata", {}):
                    m["metadata"][k] = ""
                for row in m["rows"]:
                    for k in row["data"]:
                        row["data"][k] = "A" if k == "CollectionMethod" else "0"
            self.assertIn(b"<Measures>", idss.render(z, w))
            rows = next(iter(w["measures"].values()))["rows"]
            rows.append(rows[0])
            with self.assertRaises(ValueError):
                idss.render(z, w)
