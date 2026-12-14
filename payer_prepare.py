"""Offline only. Produce a cohort and non-submittable audit summaries for independent review."""

import argparse, json, os
from pathlib import Path
import cms_v28, plan_pipeline, iq_validation, iq_qualification
from cms_v28 import digest
from common import require


def prepare(document, archive=None, people=None, chart=None):
    cohort = plan_pipeline.compile_plan(document)
    members = cohort["members"]
    require(members and len(members) <= 1000)
    summary = dict(
        source=digest(document),
        cohort=digest(cohort),
        measures={},
        rules=digest(document["rules"]),
        clinical_use=False,
        submission=False,
    )
    for rule in document["rules"]:
        key = rule["measure"]
        counts = {
            k: sum(m["measures"].get(key) == k for m in members)
            for k in ("Met", "Gap", "Excluded")
        }
        counts["outside"] = len(members) - sum(counts.values())
        counts["denominator"] = counts["Met"] + counts["Gap"]
        summary["measures"][key] = counts
    out = {"cohort": cohort, "summary": summary}
    if archive is not None:
        scores = cms_v28.run(archive, cohort, people)
        out["scores"] = scores
        changes = []
        for member in members:
            r = scores["results"][member["key"]]
            delta = r["scores"][r["segment"]] - member["raf"]["V28"]
            changes.append(
                dict(
                    key=member["key"],
                    delta=delta,
                    segment=r["segment"],
                    only_in_model=sorted(set(r["hcc"]) - set(member["current"])),
                    only_in_plan=sorted(set(member["current"]) - set(r["hcc"])),
                )
            )
        out["variance"] = changes
        summary["risk"] = dict(
            model=cms_v28.MODEL,
            archive=scores["archive"],
            members=len(changes),
            different=sum(v["delta"] != 0 for v in changes),
            net_delta_units=sum(v["delta"] for v in changes),
            absolute_delta_units=sum(abs(v["delta"]) for v in changes),
            detail=digest(changes),
        )
    if chart is not None:
        validation = iq_validation.evaluate(
            chart["records"], chart["library"], chart["model"]
        )
        summary["extraction"] = dict(
            metrics=validation["metrics"],
            model=validation["model_digest"],
            dataset=validation["dataset"],
        )
        out["validation"] = validation
    return out


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--cms", type=Path)
    args = cli.parse_args()

    def read(name):
        return json.loads((args.input / (name + ".json")).read_bytes())

    result = prepare(
        read("events"),
        args.cms.read_bytes() if args.cms else None,
        read("people") if args.cms else None,
        read("charts") if (args.input / "charts.json").exists() else None,
    )
    for product, field in [
        ("Quality", "cohort"),
        ("Risk", "scores"),
        ("Integrity", "validation"),
    ]:
        if (args.input / (product + ".json")).exists():
            result[product + "-qualification"] = iq_qualification.qualify(
                product, result[field], read(product)
            )
    args.output.mkdir(exist_ok=False)
    for key, item in result.items():
        (args.output / (key + ".json")).write_text(json.dumps(item, allow_nan=False))
