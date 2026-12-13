import base64, copy, datetime as dt, os, json, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.exceptions import InvalidSignature
from test_app import main
import analytic_lab as lab, iq_outcomes as outcomes, iq_federation as fed, analytics_acceptance as gates, command_center as cc
from checks.analytics_observations import aggregate
from cms_v28 import digest


def enc(raw):
    return base64.b64encode(raw).decode()


def round_data():
    manifest = dict(
        tenant="trial",
        nonce=enc(os.urandom(32)),
        model=lab.VERSION,
        base=[0.0] * 5,
        sites={},
    )
    keys = {}
    for site in ("aa", "bb", "cc"):
        sign = ed25519.Ed25519PrivateKey.generate()
        key = x25519.X25519PrivateKey.generate()
        manifest["sites"][site] = dict(
            verify=enc(sign.public_key().public_bytes_raw()),
            exchange=enc(key.public_key().public_bytes_raw()),
        )
        keys[site] = dict(
            sign=enc(sign.private_bytes_raw()), exchange=enc(key.private_bytes_raw())
        )
    packets = []
    plain = []
    for index, site in enumerate(keys):
        rows = [
            dict(
                reason="Underpayment" if i % 2 else "Other",
                confirmed=i % 2 == 1,
                amount=1200,
                paid=0,
            )
            for i in range(60 + index)
        ]
        packets.append(fed.mask(manifest, site, keys[site], rows))
        plain.append(lab.local(rows, manifest["base"], site))
    return manifest, packets, plain


def make_data():
    data = copy.deepcopy(cc.fixture())
    model = fed.combine(*round_data()[:2])
    rows = [
        dict(
            reason="Underpayment" if i % 2 else "Other",
            confirmed=i % 2 == 1,
            amount=1200,
            paid=0,
        )
        for i in range(240)
    ]
    model.update(
        validation=lab.validation(rows[:120], model["weights"]),
        monitor=lab.validation(rows[120:], model["weights"]),
    )
    data.update(federation=model, synthetic=False, source_digest=digest(rows))
    data["comparison"] = outcomes.comparison(
        [
            dict(
                member=str(i),
                group="A",
                outcome=i % 2 == 1,
                prediction=0.7 if i % 2 else 0.3,
                reference=0.5,
            )
            for i in range(100)
        ]
    )
    data["peers"] = outcomes.benchmark(
        [
            dict(organization=k, specialty="PT", n=20, billed=20000, paid=9000)
            for k in "ABC"
        ]
    )
    f = lab.cashflow(data["twin"])
    periods = [
        dict(
            start=str(dt.date(2023, 1, 1) + dt.timedelta(days=i * 90)),
            assumptions=data["twin"],
            net_cents=f["net_cents"][1] + 500,
            ending_backlog=f["backlog"][1] + 20,
        )
        for i in range(6)
    ]
    data["calibration"] = outcomes.backtest(data["twin"], periods)
    return data


class Evidence(unittest.TestCase):
    def test_masked_round(self):
        m, p, plain = round_data()
        self.assertEqual(
            fed.combine(m, p)["weights"], lab.aggregate(plain, m["base"])["weights"]
        )
        self.assertNotIn("delta", p[0]["body"])
        for invalid in (p[:2], p[:2] + [p[0]]):
            with self.assertRaises(ValueError):
                fed.combine(m, invalid)
        with self.assertRaises(ValueError):
            fed.combine(dict(m, tenant="elsewhere"), p)
        p[0]["body"]["n"] += 1
        with self.assertRaises(InvalidSignature):
            fed.combine(m, p)

    def test_calibration(self):
        d = make_data()
        gates.qualification(d, dt.date(2026, 12, 13))
        sim = cc.scenario(d, dict(changes={}))
        self.assertEqual(
            sim["baseline"]["net_cents"][1],
            lab.cashflow(d["twin"])["net_cents"][1] + 500,
        )
        d["twin"]["staff"] += 1
        with self.assertRaises(ValueError):
            gates.qualification(d, dt.date(2026, 12, 13))
        self.assertFalse(
            outcomes.benchmark(
                [dict(organization="x", specialty="PT", n=300, billed=50, paid=40)]
            )
        )

    def test_trajectory(self):
        tr = cc.fixture()["trajectory"]
        path = outcomes.project(tr["model"], tr["initial"], 12)
        self.assertEqual(len(path), 12)
        self.assertAlmostEqual(sum(path[-1]["expected"].values()), 600)
        with self.assertRaises(ValueError):
            outcomes.project(dict(tr["model"], brier=1), tr["initial"], 4)
        with self.assertRaises(ValueError):
            outcomes.project(tr["model"], tr["initial"], 13)
        with self.assertRaises(ValueError):
            outcomes.transitions(
                [
                    dict(days=90, member="a", initial="a", next="b", split=k)
                    for k in ("train", "holdout")
                ]
            )

    def test_remittance_network(self):
        import domain, uuid

        day = dt.date(2026, 12, 13)
        state, _ = main.change(uuid.uuid4().hex, "qa")
        rows = state["items"][:2]
        rows[1]["payer"] = rows[0]["payer"]
        edi = (
            "ST*835*101~BPR*I*2*C*ACH~TRN*1*ABC123*ORIGIN~"
            + "".join(f"CLP*{r['name']}*1*200*1~" for r in rows)
            + "SE*6*101~"
        )
        domain.apply(state, "remit", dict(edi=edi), day)
        for r in rows:
            domain.apply(
                state,
                "allocate",
                dict(id=r["id"], trace="ABC123", check="Verified"),
                day,
            )
        self.assertEqual(outcomes.networks(rows)[0]["paid_cents"], 200)
        self.assertNotEqual(rows[0]["receipts"][0], rows[1]["receipts"][0])
        domain.apply(
            state,
            "reverse",
            dict(id=rows[0]["id"], ref=rows[0]["receipts"][0], reason="return"),
            day,
        )
        self.assertEqual(outcomes.networks(rows), [])

    def test_network(self):
        rows = [
            dict(
                name=str(i),
                id=i,
                paid=50,
                owner="o",
                payer="p",
                postings=[dict(ref=x) for x in refs],
            )
            for i, refs in enumerate(["a", "ab", "b", "b"])
        ]
        rows[3]["payer"] = "q"
        self.assertEqual(outcomes.networks(rows)[0]["claims"], 3)
        rows[1]["postings"][0]["reversed"] = True
        self.assertEqual(outcomes.networks(rows)[0]["claims"], 2)

    def test_concurrency(self):
        def event(i, op="dashboard", offset=0):
            return dict(
                run="r",
                operation=op,
                start_ms=offset,
                end_ms=offset + 10,
                ok=True,
                user=str(i),
                tenant=str(i % 2),
                authenticated=True,
                projected_ms=20,
            )

        r = aggregate(
            [
                event(0),
                event(0),
                event(1),
                event(2, offset=10),
                event(0, "predict"),
                event(1, "write"),
            ]
        )[0]
        self.assertEqual((r["users"], r["tenants"], r["event_ms"]), (2, 2, 20))

    def test_signed_evidence(self):
        day = dt.date(2026, 12, 13)
        key = ed25519.Ed25519PrivateKey.generate()
        data = make_data()
        report = dict(
            synthetic=False,
            authenticated=True,
            failover_verified=True,
            end=str(day),
            inputs=digest(data),
            clinical_review="qa",
            data_rights="qa",
            national_benchmark="qa",
            federation_review="qa",
            independent_holdout="qa",
            days=[
                dict(
                    date=str(day - dt.timedelta(days=i)),
                    observed_seconds=86400,
                    core_down=1,
                    analytics_down=20,
                )
                for i in reversed(range(30))
            ],
            runs=[
                dict(
                    id=str(i),
                    users=5000,
                    tenants=2,
                    errors=0,
                    predictions=100,
                    writes=10,
                    dashboard_p95_ms=1500,
                    prediction_p95_ms=150,
                    event_ms=300,
                )
                for i in range(3)
            ],
        )
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ,
            MEDOPS_AI_DIR=folder,
            IMAGE="test",
            MEDOPS_RELEASE_PUBLIC=enc(key.public_key().public_bytes_raw()),
        ):

            def sign(name, value):
                raw = json.dumps(
                    dict(
                        kind=name,
                        image="test",
                        tenant="trial",
                        issued=str(day),
                        expires="2027-01-01",
                        owner="qa",
                        reviewer="independent",
                        approved=True,
                        data=value,
                    )
                ).encode()
                Path(folder, name + ".json").write_text(
                    json.dumps(dict(payload=enc(raw), signature=enc(key.sign(raw))))
                )

            sign("command-inputs", data)
            self.assertTrue(gates.check("trial", day))
            sign("analytics-acceptance", report)
            self.assertEqual(gates.check("trial", day), [])
            self.assertTrue(gates.check("other", day))
            for update in (
                dict(synthetic=True),
                dict(days=report["days"][1:]),
                dict(runs=report["runs"][:1]),
                dict(inputs="changed"),
            ):
                sign("analytics-acceptance", dict(report, **update))
                self.assertTrue(gates.check("trial", day))
            report["days"][0]["core_down"] = 270
            sign("analytics-acceptance", report)
            self.assertTrue(gates.check("trial", day))
