"""Partitioned plan analytics. Compute member months, gap counts and RAF variance.
Each shard holds one row per enrolled member sorted by surrogate integer key.
A manifest covers one calendar month and one target measure.
"""

import argparse, datetime as dt, hashlib, json, os, re
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from common import require
from cms_v28 import digest
from population import token

FIELDS = (
    "member",
    "eligible",
    "excluded",
    "met",
    "prior_raf",
    "current_raf",
    "allowed_cents",
    "paid_cents",
)
TOTALS = (
    "members",
    "eligible",
    "excluded",
    "met",
    "gaps",
    "prior_raf",
    "current_raf",
    "allowed_cents",
    "paid_cents",
)


def fingerprint(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def shard(inputs):
    import pyarrow.parquet as pq, pyarrow as pa, numpy as np

    path, sha = inputs
    require(not path.is_symlink() and fingerprint(path) == sha)
    parquet = pq.ParquetFile(path)
    require(
        parquet.schema_arrow.names == list(FIELDS)
        and all(
            pa.types.is_integer(x.type) and not pa.types.is_unsigned_integer(x.type)
            for x in parquet.schema_arrow
        )
    )
    last = -1
    first = None
    out = dict.fromkeys(TOTALS, 0)
    for batch in parquet.iter_batches(batch_size=65536, use_threads=False):
        require(all(not c.null_count for c in batch.columns))
        ids, e, x, m, a, b, c, d = [
            v.to_numpy().astype("int64", copy=False) for v in batch.columns
        ]
        if not len(ids):
            continue
        require(
            ids[0] > last and np.all(ids[1:] > ids[:-1]),
            "Unordered or duplicate enrolled member",
        )
        if first is None:
            first = int(ids[0])
        last = int(ids[-1])
        require(
            all(np.all((v >= 0) & (v <= 1)) for v in (e, x, m))
            and np.all(x <= e)
            and np.all(m <= e)
        )
        require(all(np.all((v >= 0) & (v <= 1000000)) for v in (a, b)))
        require(np.all((c >= 0) & (c <= 10000000000) & (d >= 0) & (d <= c)))
        met = m * (1 - x)
        for k, v in zip(
            TOTALS, [len(ids), e, x, met, e - x - met, a, b, c, d], strict=True
        ):
            out[k] += int(np.sum(v))
    require(first is not None and fingerprint(path) == sha)
    return (first, last, out)


def validate(report):
    require(
        report["kind"] == "iq-month-v1"
        and report["classification"] in ("synthetic", "retrospective")
    )
    for k in ("tenant", "plan", "measure", "version"):
        token(report[k])
    require(
        dt.date.fromisoformat(report["month"] + "-01").isoformat()[:7]
        == report["month"]
    )
    require(re.fullmatch("[a-f0-9]{64}", report["input"]))
    totals = report["totals"]
    require(
        set(totals) == set(TOTALS)
        and all(type(v) == int and 0 <= v <= 10**19 for v in totals.values())
    )
    require(
        totals["eligible"]
        == totals["excluded"] + totals["met"] + totals["gaps"]
        <= totals["members"]
        and 0 < totals["members"] <= 10**9
    )
    require(
        totals["paid_cents"] <= totals["allowed_cents"] <= totals["members"] * 10**10
    )
    require(
        max(totals["prior_raf"], totals["current_raf"]) <= totals["members"] * 1000000
    )
    require(
        set(report)
        == set(
            "kind tenant plan month measure version classification input totals".split()
        )
    )


def partitions(manifest):
    parts = manifest["parts"]
    require(
        0 < len(parts) <= 10000
        and all(re.fullmatch(r"[A-Za-z0-9_-]+\.parquet", f) for f in parts)
    )
    return sorted(parts.items())


def aggregate(root, manifest, workers=2):
    require(1 <= workers <= 32)
    parts = partitions(manifest)
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn")
    ) as pool:
        rows = pool.map(shard, [(root / name, sha) for name, sha in parts])
        return combine(manifest, rows)


def combine(manifest, rows):
    totals = dict.fromkeys(TOTALS, 0)
    last = -1
    rows = list(rows)
    require(len(rows) == len(partitions(manifest)))
    for lo, hi, row in sorted(rows, key=lambda r: r[0]):
        require(last < lo <= hi, "Overlapping member partitions")
        require(set(row) == set(TOTALS) and 0 < row["members"] <= hi - lo + 1)
        last = hi
        for k, v in row.items():
            require(type(v) == int and v >= 0)
            totals[k] += v
    result = dict(
        kind="iq-month-v1",
        input=digest(manifest),
        totals=totals,
        **{
            k: manifest[k]
            for k in ("tenant", "plan", "month", "measure", "version", "classification")
        },
    )
    validate(result)
    return result


def simulate(root, count):
    import pyarrow as pa, pyarrow.parquet as pq, numpy as np

    require(1 <= count <= 100000000)
    root.mkdir(exist_ok=False, parents=True)
    manifest = dict(
        tenant="training",
        classification="synthetic",
        plan="Sample-Plan",
        month="2025-12",
        measure="DEMO-Q",
        version="demo",
        parts={},
    )
    for start in range(0, count, 250000):
        ids = np.arange(start, min(start + 250000, count), dtype="int64")
        e = (ids % 5 != 0).astype("int8")
        x = e * (ids % 11 == 0)
        m = e * (ids % 4 != 0)
        arrays = [
            ids,
            e,
            x,
            m,
            9000 + ids % 2400,
            9500 + ids % 2700,
            40000 + ids % 7000,
            32000 + ids % 6000,
        ]
        path = root / f"part-{start}.parquet"
        pq.write_table(
            pa.table(dict(zip(FIELDS, arrays))),
            path,
            compression="zstd",
            use_dictionary=False,
        )
        manifest["parts"][path.name] = fingerprint(path)
    (root / "manifest.json").write_text(json.dumps(manifest))
    return manifest


def forecast(report, p):
    """Scenario assumptions are explicit, no actual care decisions or ROI guarantees."""
    validate(report)
    t = report["totals"]
    require(set(p) == {"reach_bps", "success_bps", "cost_cents", "avoided_cents"})
    for k, v in p.items():
        require(
            type(v) == int and 0 <= v <= (10000 if k.endswith("bps") else 100000000)
        )
    reached = t["gaps"] * p["reach_bps"] // 10000
    closed = reached * p["success_bps"] // 10000
    return dict(
        scenario=True,
        assumptions=p,
        contacted=reached,
        closed=closed,
        remaining=t["gaps"] - closed,
        modeled_net_cents=closed * p["avoided_cents"] - reached * p["cost_cents"],
        raf_delta_units=t["current_raf"] - t["prior_raf"],
        unpaid_cents=t["allowed_cents"] - t["paid_cents"],
    )


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("root", type=Path)
    cli.add_argument("--synthetic", type=int)
    cli.add_argument("--workers", type=int, default=2)
    args = cli.parse_args()
    manifest = (
        simulate(args.root, args.synthetic)
        if args.synthetic is not None
        else json.loads((args.root / "manifest.json").read_bytes())
    )
    print(json.dumps(aggregate(args.root, manifest, args.workers), sort_keys=True))
