"""Build a review package from coded events and optional isolated CMS output."""

import json, sys
from pathlib import Path
from copy import deepcopy
from common import require
from population import token
from specialties import exact
from cms_v28 import digest, run
from cohort_build import build


def compile_plan(doc):
    exact(doc, "plan start end observations rules")
    require(isinstance(doc["observations"], list) and len(doc["observations"]) <= 20000)
    rules = doc["rules"]
    require(isinstance(rules, list) and 0 < len(rules) <= 100)
    require(len({token(r["measure"]) for r in rules}) == len(rules))
    require(
        all(not m.get("measures") for m in doc["plan"]["members"]),
        "Provide raw measure inputs",
    )
    for rule in rules:
        for k in ("denominator", "exclude", "numerator"):
            require(isinstance(rule[k], list) and len(rule[k]) <= 500)
    return build(deepcopy(doc))


def package(doc, archive=None, people=None):
    cohort = compile_plan(doc)
    return dict(
        document=doc,
        cohort=digest(cohort),
        scores=run(archive, cohort, people) if archive is not None else None,
    )


if __name__ == "__main__":
    args = sys.argv[1:]
    require(len(args) in (1, 3), "Expected events.json [cms.zip people.json]")
    doc = json.loads(Path(args[0]).read_bytes())
    files = (
        [Path(args[1]).read_bytes(), json.loads(Path(args[2]).read_bytes())]
        if len(args) == 3
        else []
    )
    print(json.dumps(package(doc, *files), allow_nan=False))
