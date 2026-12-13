"""Offline processing. Keep the national reference and pilot rows in separate environments."""

import argparse, csv, json, os, datetime as dt
from pathlib import Path
from cms_v28 import digest
from common import require
from pop_data import read, emit, build, bundle
from pop_engine import analyze
from iq_operations import payload


def load(path):
    return json.loads(path.read_bytes())


def reference(folder, out):
    # Run under the data custodian. Only independently reviewed aggregates may leave this host.
    manifest = load(folder / "scope.json")
    t = dt.datetime.now(dt.timezone.utc).date()
    grant = payload(manifest, os.environ["AUTOMATION_TENANT"], t, "population-source")
    require(
        grant["approved"] is True
        and grant["rights"]
        and grant["owner"] != grant["reviewer"]
    )
    require(not any(k.startswith("SIM") for k in grant["codes"]))
    model, validation = build(
        *(
            read(folder / (name + ".jsonl"))
            for name in ("train", "calibration", "holdout")
        ),
        grant["codes"],
        grant["year"]
    )
    for rates in model["rates"].values():
        require(
            all(11 <= a <= n - 11 for a, n in rates.values()),
            "Pool sparse strata before release",
        )
    require(all(v["n"] >= 11 for v in validation["calibration"]))
    emit(
        out,
        dict(
            kind="population-reference",
            source=grant["source"],
            rights=grant["rights"],
            segment=grant["segment"],
            versions=grant["versions"],
            model=model,
            validation=validation,
            scope=digest(manifest),
            tenant=grant["tenant"],
            image=grant["image"],
            issued=str(t),
            expires=grant["expires"],
            approved=False,
        ),
    )


def prepare(folder, out):
    t = dt.datetime.now(dt.timezone.utc).date()
    tenant = os.environ["AUTOMATION_TENANT"]
    ref = payload(load(folder / "reference.json"), tenant, t, "population-reference")
    plan = load(folder / "cohort.json")
    settings = load(folder / "selection.json")
    require(
        ref["approved"] is True
        and ref["segment"] == plan["segment"]
        and ref["versions"] == plan["versions"]
    )
    require(0.01 <= settings["threshold"] <= 1)
    packet = bundle(
        plan,
        load(folder / "context.json"),
        ref["model"],
        ref["validation"],
        False,
        ref["source"],
        settings["budget"],
        settings["threshold"],
    )
    if "policy" in settings:
        packet["policy"] = settings["policy"]
    analyze(plan, packet)
    doc = dict(
        kind="population-intelligence",
        tenant=tenant,
        image=ref["image"],
        issued=str(t),
        expires=ref["expires"],
        rights=ref["rights"],
        data=packet,
        reference=digest(ref),
        owner="",
        reviewer="",
        validation_reference="",
        approved=False,
    )
    require(
        len(json.dumps(doc, separators=(",", ":")).encode()) < 1650000,
        "Partition pilot by plan before signing",
    )
    emit(out, doc)


def lake(folder, out):
    import pyarrow as pa, pyarrow.parquet as pq
    from datafusion import SessionContext
    from deltalake import write_deltalake, DeltaTable

    report = load(folder / "validation.json")
    packet = load(folder / "packet.json")
    plan = load(folder / "cohort.json")
    require(
        packet["synthetic"] is True
        and report["hash"] == digest(packet)
        and packet["cohort"] == digest(plan)
    )
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    result = analyze(plan, packet)
    raw = pa.Table.from_pylist(
        [
            dict(
                member=r["id"],
                stratum=r["context"]["stratum"],
                visits=r["context"]["visits"],
                network=r["context"]["network"],
                observed=len(r["member"]["current"]),
                prior=len(r["member"]["prior"]),
                recorded_years=len(r["context"]["history"]),
            )
            for r in read(folder / "pilot.jsonl")
        ]
    )
    pq.write_table(raw, out / "pilot.parquet")
    ctx = SessionContext()
    for name, table in [
        ("members", raw),
        ("relationships", pa.Table.from_pylist(result["graph"])),
        ("prevalence", pa.Table.from_pylist(result["prevalence"])),
    ]:
        path = str(out / name)
        write_deltalake(path, table)
        ctx.register_record_batches(
            name, [DeltaTable(path).to_pyarrow_table(engine="datafusion").to_batches()]
        )
    for name, sql in [
        (
            "network",
            "select network,stratum,count(*) as members,sum(observed) as observed,sum(prior) as prior from members group by network,stratum having count(*)>=11 order by network,stratum",
        ),
        (
            "graph",
            "select source,target,positive,n,cast(positive as double)/n as conditional_probability from relationships order by source,target",
        ),
    ]:
        table = ctx.sql(sql).to_arrow_table()
        pq.write_table(table, out / (name + ".parquet"))
        with (out / (name + ".csv")).open("x", newline="") as f:
            w = csv.DictWriter(f, fieldnames=table.column_names)
            w.writeheader()
            w.writerows(table.to_pylist())
    emit(
        out / "manifest.json",
        dict(
            dataset=report["hash"],
            members=len(raw),
            version=packet["model"]["version"],
            synthetic=True,
            edges=len(result["graph"]),
        ),
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["reference", "prepare", "lake"])
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    {"reference": reference, "prepare": prepare, "lake": lake}[a.mode](a.folder, a.out)
