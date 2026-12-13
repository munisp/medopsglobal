"""Bounded-memory historical claim scanner and ten-year, synthetic scale exercise."""

from pathlib import Path
import argparse, json, os, time, hashlib
from common import require
from cms_v28 import digest


def simulate(out, members, years, block, seed):
    import numpy as np, pyarrow as pa, pyarrow.parquet as pq

    rng = np.random.default_rng(seed)
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    require(1 <= members <= 100000000 and 2 <= years <= 30 and 0 < block <= 250000)
    for offset in range(0, members, block):
        ids = np.arange(offset, min(members, offset + block), dtype="int32")
        p = rng.integers(2, 40, size=(len(ids), 1), dtype="int16")
        with pq.ParquetWriter(
            out / f"part-{offset:010}.parquet",
            pa.schema(
                [
                    ("member", pa.int32()),
                    ("year", pa.int16()),
                    ("billed", pa.int32()),
                    ("paid", pa.int32()),
                    ("denied", pa.bool_()),
                ]
            ),
            compression="snappy",
        ) as writer:
            for year in range(2027 - years, 2027):
                billed = rng.integers(5, 201, size=len(ids) * 10, dtype="int32") * 100
                denied = (
                    rng.integers(0, 100, size=(len(ids), 10), dtype="int16") < p
                ).reshape(-1)
                paid = np.where(denied, 0, billed * 8 // 10)
                writer.write_table(
                    pa.Table.from_arrays(
                        [
                            np.repeat(ids, 10),
                            np.full(len(billed), year, dtype="int16"),
                            billed,
                            paid,
                            denied,
                        ],
                        names=["member", "year", "billed", "paid", "denied"],
                    )
                )


def score(folder, out, version):
    """One shard per disjoint sorted member range. One row group per year, same member set each year."""
    import numpy as np, pyarrow as pa, pyarrow.parquet as pq

    start = time.perf_counter()
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    totals = dict(claims=0, billed=0, paid=0, denied=0, open_cents=0, members=0)
    previous = -1
    calendar = None
    err = base = cases = 0
    for part in sorted(folder.glob("part-*.parquet")):
        source = pq.ParquetFile(part)
        years = []
        require(source.num_row_groups >= 2)
        for idx in range(source.num_row_groups):
            t = source.read_row_group(idx)
            require(all(not c.null_count for c in t.columns))
            ids, yr, b, p, d = [
                t[k].to_numpy() for k in ("member", "year", "billed", "paid", "denied")
            ]
            require(
                len(ids)
                and ids.dtype.kind == "i"
                and yr.dtype.kind == "i"
                and d.dtype.kind == "b"
                and b.dtype.kind == p.dtype.kind == "i"
            )
            require(
                (ids[1:] >= ids[:-1]).all()
                and (yr == yr[0]).all()
                and (b >= p).all()
                and (p >= 0).all()
                and b.max() <= 10**10
            )
            years.append(int(yr[0]))
            starts = np.r_[0, np.flatnonzero(ids[1:] != ids[:-1]) + 1]
            if not idx:
                keys = ids[starts]
                require(keys[0] > previous)
                previous = int(keys[-1])
                n = np.zeros(len(keys), dtype="int64")
                denied = n.copy()
            require(np.array_equal(ids[starts], keys))
            count = np.diff(np.r_[starts, len(ids)])
            failures = np.add.reduceat(d, starts, dtype="int64")
            if idx == source.num_row_groups - 1:
                # Empirical Bayes smoothing, no future information.
                prior = denied.sum() / n.sum()
                prob = (denied + 10 * prior) / (n + 10)
                err += float(
                    (failures * (1 - prob) ** 2 + (count - failures) * prob**2).sum()
                )
                base += float(
                    (failures * (1 - prior) ** 2 + (count - failures) * prior**2).sum()
                )
                cases += len(ids)
            else:
                n += count
                denied += failures
            totals["claims"] += len(ids)
            totals["denied"] += int(failures.sum())
            totals["billed"] += int(b.sum())
            totals["paid"] += int(p.sum())
            totals["open_cents"] += int(np.subtract(b, p, dtype="int64").sum())
        require(
            years == list(range(years[0], years[-1] + 1))
            and (calendar is None or years == calendar)
        )
        calendar = years
        totals["members"] += len(keys)
        pq.write_table(
            pa.table(
                dict(
                    member=keys,
                    denial_probability=prob,
                    training_claims=n,
                    training_denials=denied,
                )
            ).replace_schema_metadata({b"model": version.encode()}),
            out / part.name,
        )
    require(cases > 0 and totals["billed"] == totals["paid"] + totals["open_cents"])
    elapsed = time.perf_counter() - start
    return dict(
        **totals,
        model=version,
        years=calendar,
        seconds=round(elapsed, 3),
        members_hour=round(3600 * totals["members"] / elapsed),
        holdout=cases,
        brier=round(err / cases, 6),
        baseline_brier=round(base / cases, 6),
    )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--generate", type=int)
    parser.add_argument("--years", type=int, default=10)
    parser.add_argument("--block", type=int, default=100000)
    a = parser.parse_args()
    root = a.root
    start = time.perf_counter()
    if a.generate:
        simulate(root / "claims", a.generate, a.years, a.block, 419)
    print("Input ready", time.perf_counter() - start, flush=True)
    result = score(
        root / "claims",
        root / "scores",
        "denial-beta-v1-"
        + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16],
    )
    result.update(
        synthetic=bool(a.generate),
        elapsed_with_generation=round(time.perf_counter() - start, 2),
        parquet_bytes=sum(p.stat().st_size for p in root.glob("*/*.parquet")),
    )
    (root / "fleet.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
