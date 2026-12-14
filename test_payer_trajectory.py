import unittest, json, tempfile, importlib.util
from pathlib import Path
import payer_population as pop, payer_trajectory


@unittest.skipUnless(importlib.util.find_spec("pyarrow"), "analytics dependencies")
class Trajectory(unittest.TestCase):
    def test_membership_and_exclusions(self):
        import pyarrow as pa, pyarrow.parquet as pq

        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "a", Path(d) / "b"

            def save(root, month, rows):
                root.mkdir()
                parts = {}
                for i, values in enumerate(rows):
                    table = pa.table(
                        dict(
                            zip(
                                pop.FIELDS,
                                zip(*[(*v, 50, 60, 100, 80) for v in values]),
                            )
                        )
                    )
                    file = root / f"chunk-{i}.parquet"
                    pq.write_table(table, file)
                    parts[file.name] = pop.fingerprint(file)
                (root / "manifest.json").write_text(
                    json.dumps(
                        dict(
                            parts=parts,
                            tenant="test",
                            plan="Test",
                            month=month,
                            version="v1",
                            measure="Q",
                            classification="synthetic",
                        )
                    )
                )

            save(
                a,
                "2025-12",
                [[(1, 1, 0, 0), (2, 1, 0, 0)], [(3, 1, 0, 0), (4, 1, 0, 1)]],
            )
            save(
                b,
                "2026-01",
                [[(2, 1, 1, 0)], [(3, 1, 0, 1), (4, 1, 0, 0), (5, 1, 0, 1)]],
            )
            assumptions = dict(
                reach_bps=10000, success_bps=10000, cost_cents=0, avoided_cents=0
            )
            result = payer_trajectory.compare(a, b, assumptions)
            for field in (
                "closed",
                "reopened",
                "joined",
                "departed",
                "gap_departures",
                "gap_no_longer_eligible",
            ):
                self.assertEqual(result[field], 1)
            self.assertEqual(result["observed_minus_projected"], -2)
            with self.assertRaises(ValueError):
                payer_trajectory.compare(b, a, assumptions)
