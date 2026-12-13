"""Build one approved workspace's daily operational counts. Use a dedicated output directory."""

import os, pathlib, sys
import psycopg, pyarrow as pa, pyarrow.parquet as pq
from deltalake import write_deltalake, DeltaTable
from datafusion import SessionContext


def snapshot(dsn, tenant, path):
    if not tenant.strip():
        raise ValueError("Missing workspace")
    path = pathlib.Path(path)
    path.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(dsn, connect_timeout=5) as c:
        c.read_only = True
        rows = c.execute(
            """SELECT left(body::jsonb->>'at',10),body::jsonb->>'action',count(*)
        FROM events WHERE tenant=%s GROUP BY 1,2 ORDER BY 1,2""",
            (tenant,),
        ).fetchall()
    if not rows:
        raise ValueError("No activity for workspace")
    table = pa.table(
        dict(
            day=[r[0] for r in rows],
            action=[r[1] for r in rows],
            volume=[r[2] for r in rows],
        )
    )
    write_deltalake(str(path / "activity"), table, mode="overwrite")
    ctx = SessionContext()
    ctx.register_record_batches(
        "activity",
        [
            DeltaTable(str(path / "activity"))
            .to_pyarrow_table(engine="datafusion")
            .to_batches()
        ],
    )
    totals = ctx.sql(
        "SELECT day, CAST(SUM(volume) AS BIGINT) AS total FROM activity GROUP BY day ORDER BY day"
    ).to_arrow_table()
    pq.write_table(totals, path / "daily.tmp")
    (path / "daily.tmp").replace(path / "daily.parquet")
    return sum(totals["total"].to_pylist())


if __name__ == "__main__":
    print(
        "Events counted",
        snapshot(
            os.environ["DATABASE_URL"], os.environ["AUTOMATION_TENANT"], sys.argv[1]
        ),
    )
