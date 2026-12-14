"""Compare consecutive snapshots with stable plan-specific member keys. No individual output."""

import argparse, datetime as dt, json
from pathlib import Path
from common import require
from payer_population import combine, shard, partitions, fingerprint, forecast


def snapshot(root):
    manifest = json.loads((root / "manifest.json").read_bytes())
    ranges = sorted(
        (shard((root / name, sha)), root / name, sha)
        for name, sha in partitions(manifest)
    )
    report = combine(manifest, [r for r, _, _ in ranges])
    return report, ranges


def stream(ranges):
    import pyarrow.parquet as pq

    for _, path, sha in ranges:
        require(not path.is_symlink() and fingerprint(path) == sha)
        for batch in pq.ParquetFile(path).iter_batches(
            batch_size=65536, use_threads=False
        ):
            if not len(batch):
                continue
            ids, e, x, m, _, raf, _, paid = [v.to_numpy() for v in batch.columns]
            yield ids, e * (1 - x) * (1 + m), raf, paid
        require(fingerprint(path) == sha)


def compare(before, after, scenario):
    import numpy as np

    a, left = snapshot(before)
    b, right = snapshot(after)
    require(
        all(
            a[k] == b[k]
            for k in ("tenant", "plan", "measure", "version", "classification")
        )
    )
    require(
        (dt.date.fromisoformat(a["month"] + "-01") + dt.timedelta(days=32)).isoformat()[
            :7
        ]
        == b["month"]
    )
    projected = forecast(a, scenario)
    l, r = stream(left), stream(right)
    x, y = next(l), next(r)
    matrix = np.zeros((3, 3), dtype=np.int64)
    paid = raf = 0
    while x is not None and y is not None:
        end = min(x[0][-1], y[0][-1])
        i, j = [int(v[0].searchsorted(end, side="right")) for v in (x, y)]
        _, p, q = np.intersect1d(
            x[0][:i], y[0][:j], assume_unique=True, return_indices=True
        )
        matrix += np.bincount(3 * x[1][p] + y[1][q], minlength=9).reshape(3, 3)
        paid += int(y[3][q].sum()) - int(x[3][p].sum())
        raf += int(y[2][q].sum()) - int(x[2][p].sum())
        x = next(l, None) if i == len(x[0]) else tuple(v[i:] for v in x)
        y = next(r, None) if j == len(y[0]) else tuple(v[j:] for v in y)
    for iterator in (l, r):
        for _ in iterator:
            pass
    matched = int(matrix.sum())
    closed = int(matrix[1, 2])
    return dict(
        kind="iq-trajectory-v1",
        classification=a["classification"],
        inputs=[a["input"], b["input"]],
        months=[a["month"], b["month"]],
        retained=matched,
        departed=a["totals"]["members"] - matched,
        joined=b["totals"]["members"] - matched,
        gap_departures=a["totals"]["gaps"] - int(matrix[1].sum()),
        gap_no_longer_eligible=int(matrix[1, 0]),
        closed=closed,
        still_open=int(matrix[1, 1]),
        reopened=int(matrix[2, 1]),
        ordered_states=["outside_denominator", "gap", "met"],
        transition_counts=matrix.tolist(),
        retained_paid_delta_cents=paid,
        retained_raf_delta_units=raf,
        assumptions=scenario,
        projected_closures=projected["closed"],
        observed_minus_projected=closed - projected["closed"],
        interpretation="Descriptive only. Observed closures cannot be attributed to an intervention.",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "scenario"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    print(
        json.dumps(
            compare(args.before, args.after, json.loads(args.scenario.read_bytes())),
            sort_keys=True,
        )
    )
