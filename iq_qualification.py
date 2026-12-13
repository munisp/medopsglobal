"""Offline comparison with independent customer fixtures. Output excludes member rows."""

import json, sys, re
from pathlib import Path
from common import require, text
from cms_v28 import ARCHIVE, SEGMENTS, digest


def integer(n, minimum=0):
    require(type(n) is int and n >= minimum)
    return n


def validate(product, result):
    require(result["product"] == product and result["matched"] is True)
    integer(result["cases"], 1)
    for field in ["actual", "reference"] + {
        "Risk": [],
        "Integrity": ["library", "model"],
        "Quality": ["versions"],
    }[product]:
        require(re.fullmatch("[a-f0-9]{64}", result[field]))
    if product == "Risk":
        require(
            result["archive"] == ARCHIVE
            and result["scores"] == len(SEGMENTS) * result["cases"]
        )
    if product == "Quality":
        integer(result["measures"], 1)


def qualify(product, actual, reference):
    require(
        text(reference, "owner").casefold() != text(reference, "reviewer").casefold()
    )
    minimum = integer(reference["minimum"], 1)
    result = dict(product=product, actual=digest(actual), reference=digest(reference))
    if product == "Risk":
        require(
            actual["archive"] == ARCHIVE and actual["cohort"] == reference["cohort"]
        )
        rows = actual["results"]
        expected = reference["results"]
        require(set(rows) == set(expected) and len(rows) >= minimum)
        for k, row in rows.items():
            require(set(row["scores"]) == set(SEGMENTS) and row["segment"] in SEGMENTS)
            for name in SEGMENTS:
                integer(row["scores"][name])
            require(
                isinstance(row["hcc"], list)
                and all(re.fullmatch(r"HCC[0-9]{1,3}", h) for h in row["hcc"])
            )
            require(digest(row) == digest(expected[k]), "Risk comparison failed")
        result.update(
            cases=len(rows), scores=len(rows) * len(SEGMENTS), archive=ARCHIVE
        )
    elif product == "Quality":
        for k in ("plan", "period", "versions", "segment"):
            require(actual[k] == reference[k])
        rows = {m["key"]: m["measures"] for m in actual["members"]}
        require(len(rows) == len(actual["members"]) and len(rows) >= minimum)
        require(
            digest(rows) == digest(reference["results"]), "Quality comparison failed"
        )
        measures = set(reference["measures"])
        require(measures and measures == {k for row in rows.values() for k in row})
        for k in measures:
            values = {row[k] for row in rows.values() if k in row}
            require(
                values == {"Gap", "Met", "Excluded"}, "Incomplete measure scenarios"
            )
        result.update(
            cases=len(rows), measures=len(measures), versions=digest(actual["versions"])
        )
    elif product == "Integrity":
        m = actual["model"]
        require(
            actual["model_digest"] == digest(m)
            and reference["dataset"] == actual["dataset"]
        )
        require(reference["library"] == m["library"])
        groups = reference["groups"]
        require(
            isinstance(groups, list)
            and groups
            and "overall" not in groups
            and set(actual["metrics"]) == set(groups) | {"overall"}
        )
        for c in actual["metrics"].values():
            integer(c["documents"], minimum)
            gold, flagged, hits = (
                integer(c["gold"], 1),
                integer(c["flagged"], 1),
                integer(c["hits"]),
            )
            require(hits <= min(gold, flagged))
            for name, n in (("precision_bps", flagged), ("recall_bps", gold)):
                threshold = integer(reference[name], 1)
                require(
                    threshold <= 10000 and hits * 10000 >= n * threshold,
                    "Clinical threshold missed",
                )
        result.update(
            cases=actual["metrics"]["overall"]["documents"],
            model=digest(dict(library=m["library"], weights=m["weights"])),
            library=m["library"],
        )
    else:
        raise ValueError("Unknown product")
    result["matched"] = True
    validate(product, result)
    return result


if __name__ == "__main__":
    try:
        product, a, b = sys.argv[1:]
        print(
            json.dumps(
                qualify(
                    product,
                    json.loads(Path(a).read_bytes()),
                    json.loads(Path(b).read_bytes()),
                ),
                sort_keys=True,
            )
        )
    except Exception:
        sys.exit(
            "BLOCKED: invalid input, insufficient coverage or mismatch. Review the protected comparison records."
        )
