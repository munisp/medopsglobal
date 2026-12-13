import unittest, datetime as dt, os
import analytic_lab, lab_evidence as ref, lab_review, simulation_lab as lab, certification
from checks.lab_uptime import summarize
from cms_v28 import digest


def fixtures():
    monthly = [
        dict(
            month=f"2024-{i:02d}",
            leads=100,
            wins=3,
            activated=3,
            lost=3,
            opening=100,
            closing=100,
            mrr=300000,
            acquisition=15000,
        )
        for i in range(1, 13)
    ]
    twin = analytic_lab.demo()["twin"]
    f = analytic_lab.cashflow(twin)
    windows = [
        dict(
            start=str(dt.date(2023, 1, 1) + dt.timedelta(days=90 * i)),
            assumptions=twin,
            net_cents=f["net_cents"][1] + 55,
            ending_backlog=f["backlog"][1] + 1,
        )
        for i in range(6)
    ]
    cases = []
    for guide, tests in certification.TESTS.items():
        for name in ["approval", "negative", *tests.split()]:
            value = "Rejected" if name == "negative" else "Accepted"
            cases.append(
                dict(route="A", guide=guide, case=name, expected=value, observed=value)
            )
    clinical = [
        dict(
            member=str(i), group="A", outcome=i % 2 == 0, prediction=0.5, reference=0.4
        )
        for i in range(100)
    ]
    return dict(sales=monthly, periods=windows, payer=cases, clinical=clinical)


class Validation(unittest.TestCase):
    def test_full_reference(self):
        evidence = fixtures()
        inputs = ref.sales(evidence["sales"])["calibrated"]
        result = ref.attach(lab.run(dict(inputs, paths=100)), evidence)
        data = result["engines"]
        self.assertTrue(data["Payers"]["route_comparison"]["all_matched"])
        self.assertEqual(
            data["Financial forecast"]["backtest"]["net_cents"]["offset"], 55
        )
        self.assertEqual(data["Company operations"]["backtest"]["holdout"], 3)
        self.assertEqual(data["Clinical review"]["independent_groups"][0]["n"], 100)
        self.assertFalse(result["production_approved"])
        self.assertEqual(result.pop("run"), digest(result))

    def test_gaps(self):
        evidence = fixtures()
        cases = evidence["payer"]
        self.assertEqual(ref.compare_routes(cases[1:])["missing"], 1)
        with self.assertRaises(ValueError):
            ref.compare_routes(cases + cases[:1])
        cases[0]["observed"] = "Review"
        self.assertFalse(ref.compare_routes(cases)["all_matched"])
        rows = evidence["sales"]
        rows[-1]["wins"] = 21
        self.assertEqual(ref.sales(rows)["wins_mae"], 6)
        rows[-1]["month"] = "2024-11"
        with self.assertRaises(ValueError):
            ref.sales(rows)

    def test_routing(self):
        q = dict(
            kind="Discovery",
            conflict=False,
            evidence=[dict(source="visit", direction="support")] * 2,
        )
        self.assertFalse(lab_review.prioritize(q))
        q["evidence"].append(dict(source="lab", direction="support"))
        self.assertTrue(lab_review.prioritize(q))
        q["conflict"] = True
        self.assertFalse(lab_review.prioritize(q))
        batch = lab_review.holdout([507])
        self.assertEqual(batch["totals"]["members"], 500)

    def test_control(self):
        for name in ("Baseline", "Eligibility screening"):
            r = lab.run(dict(lab.PRESETS[name], paths=100))["engines"]
            v = r["Payers"]
            c = v["comparison"]
            self.assertEqual(v["tp"] + v["fn"], c["tp"] + c["fn"])
            if name == "Baseline":
                self.assertEqual(v["tp"], c["tp"])
            else:
                self.assertGreater(v["tp"], c["tp"])
            for chart in r["Clinical review"]["examples"]:
                days = [x["day"] for x in chart["events"]]
                self.assertEqual(days, sorted(days))

    def test_duration(self):
        def series(core, analytics):
            for i in range(43200):
                yield dict(
                    minute=i * 60,
                    core_down=min(60, max(0, core - i * 60)),
                    analytics_down=min(60, max(0, analytics - i * 60)),
                )

        for i in (0, 1):
            report = summarize(series(259 + i, 1296 + i))
            self.assertEqual(report["core_pass"], i == 0)
            self.assertEqual(report["analytics_pass"], i == 0)
        with self.assertRaises(ValueError):
            summarize([])
        with self.assertRaises(ValueError):
            summarize(series(0, 0), now=100)
        row = next(series(0, 0))
        with self.assertRaises(ValueError):
            summarize([row, row])

    @unittest.skipUnless(os.getenv("IDSS_ARCHIVE"), "MY2026 archive required")
    def test_schema(self):
        from pathlib import Path

        self.assertEqual(
            len(ref.official(Path(os.environ["IDSS_ARCHIVE"]).read_bytes())["lines"]), 6
        )
