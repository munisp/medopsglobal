"""Distance and access analysis on synthetic or approved aggregated points only."""

import os, csv, math, sys, pathlib, json
import pyarrow as pa, pyarrow.parquet as pq
from datafusion import SessionContext
from deltalake import write_deltalake, DeltaTable


def measure(x):
    lat, lon, lat2, lon2 = [
        math.radians(float(x[k])) for k in ("lat", "lon", "hub_lat", "hub_lon")
    ]
    if max(abs(lat), abs(lat2)) > math.pi / 2 or max(abs(lon), abs(lon2)) > math.pi:
        raise ValueError("Invalid coordinates")
    a = (
        math.sin((lat - lat2) / 2) ** 2
        + math.cos(lat) * math.cos(lat2) * math.sin((lon - lon2) / 2) ** 2
    )
    return dict(
        region=x["region"],
        volume=int(x["volume"]),
        km=round(12742 * math.asin(math.sqrt(min(1, a))), 2),
    )


if __name__ == "__main__":
    path = pathlib.Path("warehouse")
    path.mkdir(exist_ok=True)
    with open(sys.argv[1] if len(sys.argv) > 1 else "lake/example.csv") as f:
        rows = list(csv.DictReader(f))
    pq.write_table(pa.Table.from_pylist(rows), path / "bronze.parquet")
    if "--ray" in sys.argv:
        address = os.environ.get("RAY_ADDRESS", "")
        if not address.startswith("ray://"):
            raise ValueError("Supply an approved Ray Client cluster address")
        import ray

        ray.init(address=address)
        fn = ray.remote(measure)
        clean = ray.get([fn.remote(x) for x in rows])
        ray.shutdown()
    else:
        clean = list(map(measure, rows))
    write_deltalake(str(path / "silver"), pa.Table.from_pylist(clean), mode="overwrite")
    ctx = SessionContext()
    ctx.register_record_batches(
        "coverage",
        [
            DeltaTable(str(path / "silver"))
            .to_pyarrow_table(engine="datafusion")
            .to_batches()
        ],
    )
    result = ctx.sql(
        "SELECT region,sum(volume) as volume,round(sum(km*volume)/nullif(sum(volume),0),2) as weighted_km,sum(case when km>25 then volume else 0 end) as beyond_25km FROM coverage GROUP BY region ORDER BY region"
    ).to_arrow_table()
    pq.write_table(result, path / "gold.parquet")
    print(json.dumps(result.to_pylist()))
