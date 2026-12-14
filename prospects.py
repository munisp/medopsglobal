"""NPPES organization CSV to bounded outreach batches. No people or addresses."""

import argparse, csv, json, re
from pathlib import Path
import outreach


def organizations(rows, states, taxonomies):
    seen = set()
    for row in rows:
        npi = row["NPI"].strip()
        if (
            row["Entity Type Code"] != "2"
            or row.get("NPI Deactivation Date")
            or not re.fullmatch("[0-9]{10}", npi)
        ):
            continue
        name = row["Provider Organization Name (Legal Business Name)"].strip()
        region = row["Provider Business Practice Location Address State Name"]
        if not name or len(name) > 90 or region not in states:
            continue
        if not any(
            row.get("Healthcare Provider Taxonomy Code_" + str(i)) in taxonomies
            for i in range(1, 16)
        ):
            continue
        key = outreach.canonical(name)
        if not key or key in seen:
            continue
        seen.add(key)
        yield dict(
            company=name,
            state=region,
            track="Practice",
            locations=0,
            need=False,
            buyer=False,
            source="NPI-" + npi,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--states", default="MD,VA,DC")
    p.add_argument("--taxonomies", required=True)
    args = p.parse_args()
    args.output.mkdir(mode=0o700)
    with args.csv.open(encoding="utf-8-sig", newline="") as f:
        import itertools

        rows = organizations(
            csv.DictReader(f),
            set(args.states.split(",")),
            set(args.taxonomies.split(",")),
        )
        count = 0
        while batch := list(itertools.islice(rows, 250)):
            (args.output / f"organizations-{count:05d}.json").write_text(
                json.dumps(batch)
            )
            count += 1
        print(count, "batches prepared for review")
