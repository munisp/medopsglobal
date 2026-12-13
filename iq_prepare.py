"""Prepare offline IQ inputs. No network requests or signing keys."""

import json, sys, base64, datetime as dt
from pathlib import Path
from common import text, require
from cms_v28 import digest


def encounter(bundle, selection):
    """Select one finished encounter and final inline text documents from a local R4 export."""
    require(bundle["resourceType"] == "Bundle")
    patient = text(selection, "patient")
    visit = text(selection, "encounter")
    require(patient.startswith("Patient/") and visit.startswith("Encounter/"))
    records = {}
    for entry in bundle["entry"]:
        resource = entry["resource"]
        key = resource["resourceType"] + "/" + resource["id"]
        require(key not in records, "Duplicate resource")
        records[key] = resource
    require(patient in records)
    e = records[visit]
    require(e["status"] == "finished" and e["subject"]["reference"] == patient)
    day = dt.date.fromisoformat(e["period"]["start"][:10])
    require(day.isoformat() == selection["service"])
    documents = selection["documents"]
    require(
        isinstance(documents, list) and 0 < len(documents) == len(set(documents)) <= 20
    )
    pages = []
    for k in documents:
        d = records[k]
        require(
            d["resourceType"] == "DocumentReference"
            and d["status"] == "current"
            and d["docStatus"] == "final"
        )
        require(
            d["subject"]["reference"] == patient
            and [x["reference"] for x in d["context"]["encounter"]] == [visit]
        )
        require(len(d["content"]) == 1)
        a = d["content"][0]["attachment"]
        require(
            a["contentType"].lower().split(";")[0] == "text/plain" and not a.get("url")
        )
        body = base64.b64decode(a["data"], validate=True).decode("utf-8")
        require(body.strip())
        pages.append(body)
    body = "\f".join(pages)
    require(len(body) <= 180000)
    return dict(
        claim=text(selection, "claim"),
        source=text(selection, "source", 100),
        service=day.isoformat(),
        body=body,
        provenance=digest([e, *[records[k] for k in documents]]),
    )


def promote(report, scope):
    m = report["model"]
    require(
        report["model_digest"] == digest(m)
        and report["metrics"]["overall"]["documents"] > 0
    )
    require(set(scope) == set("tenant image validation issued expires".split()))
    return dict(scope, kind="iq_model", library=m["library"], weights=m["weights"])


if __name__ == "__main__":
    op, first, second = sys.argv[1:]
    print(
        json.dumps(
            {"encounter": encounter, "model": promote}[op](
                json.loads(Path(first).read_bytes()),
                json.loads(Path(second).read_bytes()),
            ),
            ensure_ascii=False,
            allow_nan=False,
        )
    )
