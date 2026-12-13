"""Prepare exact regulatory files on a protected runner. No network or signing keys."""

import argparse, json, re, hashlib
from pathlib import Path
from common import require
from cms_v28 import digest
import idss, x12

ROUTES = {"IDSS": "Quality", "ConnectDirect": "Risk", "TIBCO": "Risk"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encounter(raw, profile):
    # This is a separately sourced MA encounter, never a score or a recapture suggestion.
    value = raw.decode("ascii").replace("~\r\n", "~").replace("~\n", "~")
    require(value.isprintable() and value.endswith("~"))
    isa, transactions, _ = x12.parse(value)
    require(
        isa[15] == profile["usage"]
        and isa[6].strip() == profile["sender"]
        and isa[8].strip() == profile["receiver"]
    )
    kinds = {k for k, _ in transactions}
    require(len(kinds) == 1 and kinds <= {"837P", "837I"})
    count = 0
    for _, body in transactions:
        n = sum(row[0] == "CLM" for row in body)
        require(0 < n <= 5000)
        count += n
    require(
        count
        <= (
            85000 if profile["route"] == "ConnectDirect" and kinds == {"837P"} else 5000
        )
    )
    require(x12.guide_check(value), "External 837 guide check failed")
    wire = (
        b"\r\n".join(
            value[i : i + 80].ljust(80).encode("ascii")
            for i in range(0, len(value), 80)
        )
        + b"\r\n"
    )
    return wire, dict(
        format=next(iter(kinds)),
        count=count,
        control=sha(
            ("|".join([profile["sender"], profile["receiver"], isa[13]])).encode()
        ),
    )


def check_totals(details, results, mappings):
    # Explicit reconciliation only. Never assume a local gap rate is a HEDIS numerator.
    totals = {}
    for row in details["current"]:
        metrics = totals.setdefault(
            row["measure"], dict(eligible=0, met=0, excluded=0, gaps=0)
        )
        for k in metrics:
            metrics[k] += row[k]
    covered = set()
    for item in mappings:
        code = item["code"]
        group = results["measures"][code]
        found = [
            x
            for x in group["rows"]
            if x["metric"] == item["metric"] and x["strata"] == item["strata"]
        ]
        require(len(found) == 1 and item["fields"])
        for local, external in item["fields"].items():
            require(
                str(totals[item["measure"]][local]) == str(found[0]["data"][external]),
                "Measure aggregate differs",
            )
        covered.add(code)
    require(
        covered == set(results["measures"]),
        "Crosswalk required for each reported measure",
    )


def prepare(export, profile, source, archive=None):
    report = export["report"]
    approval = export["approval"]
    route = profile["route"]
    require(profile["usage"] in ("T", "P") and ROUTES[route] == report["product"])
    require(
        report["tenant"] == profile["tenant"] and approval["digest"] == digest(report)
    )
    require(
        profile["period"] == report["period"] and profile["cohort"] == report["cohort"]
    )
    require(profile["usage"] == "T" or approval["approval"] != "sandbox")
    if route == "IDSS":
        results = json.loads(source)
        require(profile["period"] == "2026" and results["line"] == profile["line"])
        require(
            str(results["metadata"]["SubmissionId"]) == profile["submission"]
            and str(results["metadata"]["OrganizationId"]) == profile["organization"]
        )
        require(
            report["details"].get("end", "2026")[:4] == "2026", "Check measurement year"
        )
        segments = {
            "Medicare": "Medicare Advantage",
            "Commercial": "Commercial",
            "Exchange": "Commercial",
            "Medicaid": "Medicaid",
            "LTSS": "Medicaid",
            "MedicaidQrs": "Medicaid",
        }
        require(segments[results["line"]] == report["segment"], "Wrong product segment")
        check_totals(report["details"], results, profile["crosswalk"])
        wire = idss.render(archive, results)
        info = dict(
            format=results["line"],
            control=digest(
                [
                    profile["organization"],
                    profile["submission"],
                    results["line"],
                    profile["period"],
                ]
            ),
            count=len(results["measures"]),
            archive=idss.ARCHIVE,
        )
    else:
        require(
            report["segment"] == "Medicare Advantage"
            and report["details"]["calculation"]
        )
        wire, info = encounter(source, profile)
    require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,119}", profile["filename"]))
    manifest = dict(
        kind="MedOps-filing-1",
        tenant=report["tenant"],
        image=profile["image"],
        period=report["period"],
        product=report["product"],
        report=approval["digest"],
        approval=approval["approval"],
        route=route,
        usage=profile["usage"],
        filename=profile["filename"],
        profile=digest(profile),
        payload=sha(wire),
        source=sha(source),
        issued=profile["issued"],
        expires=profile["expires"],
        checks=profile["checks"],
        **info
    )
    return manifest, wire


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    for name in ("report", "profile", "source", "out"):
        a.add_argument(name, type=Path)
    a.add_argument("--archive", type=Path)
    p = a.parse_args()
    try:
        m, b = prepare(
            json.loads(p.report.read_bytes()),
            json.loads(p.profile.read_bytes()),
            p.source.read_bytes(),
            p.archive.read_bytes() if p.archive else None,
        )
        p.out.mkdir(mode=0o700, exist_ok=False)
        (p.out / m["payload"]).write_bytes(b)
        (p.out / m["source"]).write_bytes(p.source.read_bytes())
        (p.out / m["profile"]).write_text(
            json.dumps(
                json.loads(p.profile.read_bytes()),
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        (p.out / "manifest.json").write_text(json.dumps(m, sort_keys=True))
    except Exception:
        raise SystemExit(
            "Filing blocked. Verify report, route, period, source, validation and new output directory."
        )
