"""Offline MY 2026 IDSS XML generation from authorized measure results.
Keep the official package, licensed specifications and all results outside Git.
"""

import argparse, hashlib, io, json, zipfile
from pathlib import Path
from common import require
from cms_v28 import digest

ARCHIVE = "8c6b2903c8703d3f302375765cc22b0e832cead1515fffeb85ca34b5d120cf1e"
LINES = ("Commercial", "Exchange", "LTSS", "Medicaid", "MedicaidQrs", "Medicare")


def templates(archive, line):
    from lxml import etree

    require(
        line in LINES and hashlib.sha256(archive).hexdigest() == ARCHIVE,
        "Check NCQA release",
    )
    schema = "MACQRS" if line == "MedicaidQrs" else line.upper()
    with zipfile.ZipFile(io.BytesIO(archive)) as z:

        def read(prefix):
            names = [n for n in z.namelist() if n.startswith(prefix)]
            require(len(names) == 1)
            return etree.fromstring(
                z.read(names[0]),
                etree.XMLParser(
                    no_network=True, resolve_entities=False, load_dtd=False
                ),
            )

        return read("XML Import Templates/" + line + "_"), etree.XMLSchema(
            read("Schemas/" + schema + "_")
        )


def worksheet(archive, line, selected=None):
    root, _ = templates(archive, line)
    metadata = {e.tag: None for e in root.find("Metadata")}
    metadata.update(
        ProductLine="Medicaid" if line in ("MedicaidQrs", "LTSS") else line,
        MeasurementYear="2026",
    )
    measures = {}
    for m in root.find("Measures"):
        if selected is not None and m.tag not in selected:
            continue
        fields = {}
        if m.get("measure-version-id") is not None:
            fields["version"] = None
        for node in m:
            if node.tag == "Metadata":
                fields["metadata"] = {k.tag: None for k in node}
                continue
            strat = node.find("Stratification")
            cells = {v.tag: v.text for v in strat} if strat is not None else {}
            fields.setdefault("rows", []).append(
                dict(
                    metric=node.tag,
                    strata=cells,
                    data={v.tag: None for v in node.find("Data")},
                )
            )
        measures[m.tag] = fields
    require(
        measures and (selected is None or set(selected) == set(measures)),
        "Unknown or empty measure selection",
    )
    return dict(line=line, metadata=metadata, measures=measures)


def fill(node, values):
    require(
        isinstance(values, dict) and set(values) == {x.tag for x in node},
        "Template field mismatch",
    )
    for x in node:
        value = values[x.tag]
        require(
            type(value) in (str, int) and len(str(value)) <= 1024,
            "Complete each cell explicitly",
        )
        x.text = str(value)


def render(archive, results):
    from lxml import etree

    line = results["line"]
    root, schema = templates(archive, line)
    fields = results["metadata"]
    require(
        fields["ProductLine"]
        == ("Medicaid" if line in ("LTSS", "MedicaidQrs") else line)
        and str(fields["MeasurementYear"]) == "2026"
    )
    for k in ("OrganizationId", "SubmissionId"):
        require(
            str(fields[k]).isascii() and str(fields[k]).isdigit() and int(fields[k]) > 0
        )
    fill(root.find("Metadata"), fields)
    parent = root.find("Measures")
    chosen = results["measures"]
    require(
        isinstance(chosen, dict) and chosen and set(chosen) <= {n.tag for n in parent}
    )
    for m in list(parent):
        if m.tag not in chosen:
            parent.remove(m)
            continue
        data = chosen[m.tag]
        expected = {"rows"}
        if "measure-version-id" in m.attrib:
            require(isinstance(data["version"], str) and data["version"].strip())
            m.set("measure-version-id", data["version"])
            expected.add("version")
        if m.find("Metadata") is not None:
            fill(m.find("Metadata"), data["metadata"])
            expected.add("metadata")
        require(set(data) == expected)
        items = {}
        for row in data["rows"]:
            require(set(row) == {"metric", "strata", "data"})
            key = digest([row["metric"], row["strata"]])
            require(key not in items, "Duplicate stratum")
            items[key] = row["data"]
        populated = False
        for node in m:
            if node.tag == "Metadata":
                continue
            strat = node.find("Stratification")
            cells = {v.tag: v.text for v in strat} if strat is not None else {}
            key = digest([node.tag, cells])
            require(key in items, "Missing stratum")
            values = items.pop(key)
            fill(node.find("Data"), values)
            populated |= any(str(x).strip() != "" for x in values.values())
        require(not items and populated, "Unmatched rows or empty measure")
    require(schema.validate(root), "Official IDSS schema rejected the result")
    return etree.tostring(root, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("archive", type=Path)
    p.add_argument("output", type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--line", choices=LINES)
    group.add_argument("--results", type=Path)
    p.add_argument("--measures", nargs="+")
    a = p.parse_args()
    try:
        content = a.archive.read_bytes()
        if a.line:
            out = json.dumps(worksheet(content, a.line, a.measures), indent=2).encode()
        else:
            out = render(content, json.loads(a.results.read_bytes()))
        with a.output.open("xb") as f:
            f.write(out)
    except Exception:
        raise SystemExit(
            "IDSS generation blocked. Check approved archive, year, product, complete fields and unused output path."
        )
