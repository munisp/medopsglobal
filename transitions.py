"""Offline migration into revenue operations. No writes to a vendor or patient record."""

import csv, io, re, datetime as dt, json
from pathlib import Path
from common import require
from cms_v28 import digest

columns = {
    "id": "encounterid visitid claimid accountkey",
    "line": "lineid linenumber servicekey",
    "site": "facility location clinic",
    "payer": "plan planid insurer",
    "service": "dos dateofservice servicedate",
    "code": "procedure cpt hcpcs",
    "units": "quantity count",
    "charge": "chargecents billedcents",
    "paid": "paidcents paymentcents",
    "responsibility": "patientcents patientresponsibilitycents",
    "other": "adjustmentcents othercents",
}
money = ("charge", "paid", "responsibility", "other")


def token(x):
    require(isinstance(x, str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", x))
    return x


def suggest(header):
    require(0 < len(header) <= 64 and len(set(header)) == len(header))
    # Exact aliases only. No inferred money units.
    return {
        k: [
            v
            for v in header
            if re.sub("[^a-z0-9]", "", v.lower()) in [k] + aliases.split()
        ]
        for k, aliases in columns.items()
    }


def convert(packet):
    source = token(packet["source"])
    raw = packet["csv"]
    require(type(raw) == str and len(raw) <= 4000000)
    reader = csv.DictReader(io.StringIO(raw), strict=True)
    candidates = suggest(reader.fieldnames)
    mapping = packet["mapping"]
    require(
        set(mapping) == set(columns)
        and len(set(mapping.values())) == len(columns)
        and set(mapping.values()) == set(reader.fieldnames),
        "Map each field once and omit extraneous columns",
    )
    require(packet["units"] == "USD cents")
    encounters = {}
    keys = set()
    totals = dict.fromkeys(money, 0)
    for row in reader:
        require(None not in row and len(keys) < 10000)
        r = {k: token(row[v]) for k, v in mapping.items()}
        require(dt.date.fromisoformat(r["service"]).isoformat() == r["service"])
        key = (r["id"], r["line"])
        require(key not in keys, "Duplicate service line")
        keys.add(key)
        head = {k: r[k] for k in ("id", "site", "payer", "service")}
        encounter = encounters.setdefault(r["id"], dict(head, ehr=source, lines=[]))
        require(
            all(encounter[k] == v for k, v in head.items()),
            "Conflicting encounter identity",
        )
        line = dict(code=r["code"])
        for k in (*money, "units"):
            require(re.fullmatch("[0-9]{1,11}", r[k]))
            line[k] = int(r[k])
            if k in totals:
                totals[k] += line[k]
        require(0 < line["units"] <= 10000)
        encounter["lines"].append(line)
    require(keys)
    totals.update(lines=len(keys), encounters=len(encounters))
    require(
        all(type(v) == int for v in packet["control"].values())
        and totals == packet["control"],
        "Source controls do not balance",
    )
    out = list(encounters.values())
    return out, dict(
        totals=totals,
        source=source,
        source_hash=digest(raw),
        mapping=digest(mapping),
        result_hash=digest(out),
        crosswalk=digest(sorted(keys)),
        unmatched_headers=sum(len(x) != 1 for x in candidates.values()),
    )


def compare(p):
    converted, provenance = convert(p)
    from revenue_portfolio import ingest, portfolio

    analysis = portfolio(ingest(p["rates"]), converted, p["as_of"])
    return dict(
        **provenance,
        analysis_hash=digest(analysis),
        reconciled=analysis["totals"],
        cutover=False
    )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    if args.output is None:
        print(json.dumps(suggest(next(csv.reader(io.StringIO(args.file.read_text()))))))
    else:
        p = json.loads(args.file.read_text())
        summary = compare(p)
        record = dict(
            rates=p["rates"],
            data=dict(
                as_of=p["as_of"],
                encounters=convert(p)[0],
                uplift_bps=0,
                success_bps=5000,
                cost=0,
                capacity={},
            ),
        )
        args.output.mkdir(mode=0o700)
        for name, value in (("revenue", record), ("manifest", summary)):
            (args.output / (name + ".json")).write_text(json.dumps(value))
