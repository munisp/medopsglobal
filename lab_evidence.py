"""Local aggregate calibration and comparisons. Outputs are simulation evidence only."""

import datetime as dt
from statistics import mean
from common import require
from cms_v28 import digest
import iq_outcomes, idss, certification


def sales(rows):
    require(len(rows) >= 12)
    last = None
    for r in rows:
        date = dt.date.fromisoformat(r["month"] + "-01")
        require(date < dt.date.today().replace(day=1))
        month = date.year * 12 + date.month
        require(last is None or month == last + 1)
        last = month
        for k in (
            "leads",
            "wins",
            "lost",
            "opening",
            "activated",
            "closing",
            "mrr",
            "acquisition",
        ):
            require(type(r[k]) is int and r[k] >= 0)
        require(
            r["wins"] <= r["leads"]
            and r["lost"] <= r["opening"]
            and r["closing"] == r["opening"] - r["lost"] + r["activated"]
        )
    require(all(a["closing"] == b["opening"] for a, b in zip(rows, rows[1:])))

    def fit(window):
        def total(k):
            return sum(r[k] for r in window)

        require(
            min(total(k) for k in ("leads", "opening", "closing", "wins", "mrr")) > 0
        )
        return dict(
            leads=round(mean(x["leads"] for x in window)),
            win_bps=round(10000 * total("wins") / total("leads")),
            churn_bps=round(10000 * total("lost") / total("opening")),
            price=round(total("mrr") / total("closing")),
            cac=round(total("acquisition") / total("wins")),
            customers=window[-1]["closing"],
        )

    split = len(rows) * 3 // 4
    model = fit(rows[:split])
    hold = rows[split:]
    scores = {}
    for actual, denominator, rate in [
        ("wins", "leads", "win_bps"),
        ("lost", "opening", "churn_bps"),
    ]:
        errors = [abs(r[actual] - r[denominator] * model[rate] / 10000) for r in hold]
        scores[actual + "_mae"] = round(mean(errors), 3)
    return dict(calibrated=fit(rows), train=split, holdout=len(hold), **scores)


def compare_routes(cases):
    # One independently expected outcome per pseudonymous route and transaction case.
    groups = {}
    seen = set()
    for r in cases:
        key = (r["route"], r["guide"])
        require(
            isinstance(key[0], str) and key[0].strip() and key[1] in certification.TESTS
        )
        scenario = r["case"]
        require(
            scenario in {"approval", "negative", *certification.TESTS[key[1]].split()}
        )
        require(
            (*key, scenario) not in seen
            and r["expected"] in ("Accepted", "Rejected", "Review")
            and r["observed"] in ("Accepted", "Rejected", "Review")
        )
        seen.add((*key, scenario))
        require(scenario != "negative" or r["expected"] == "Rejected")
        if scenario == "approval":
            require(r["expected"] == "Accepted")
        groups.setdefault(key, []).append(r["expected"] == r["observed"])
    require(groups)
    missing = sum(
        2 + len(certification.TESTS[k[1]].split()) - len(v) for k, v in groups.items()
    )
    return dict(
        routes=len(set(k[0] for k in groups)),
        guide_pairs=len(groups),
        matched=sum(sum(v) for v in groups.values()),
        cases=len(seen),
        missing=missing,
        all_matched=not missing and all(all(v) for v in groups.values()),
    )


def official(archive):
    """Synthetic zero-cell round trip using each pinned IDSS template and schema."""
    results = {}
    for line in idss.LINES:
        data = idss.worksheet(archive, line)
        for k, v in data["metadata"].items():
            if v is None:
                data["metadata"][k] = ""
        data["metadata"].update(SubmissionId=1, OrganizationId=1)
        for measure in data["measures"].values():
            if "version" in measure:
                measure["version"] = "00000000-0000-4000-8000-000000000001"
            for k in measure.get("metadata", {}):
                measure["metadata"][k] = ""
            for row in measure["rows"]:
                for k in row["data"]:
                    row["data"][k] = "A" if k == "CollectionMethod" else "0"
        xml = idss.render(archive, data)
        require(b"<Measures>" in xml)
        results[line] = dict(measures=len(data["measures"]), bytes=len(xml))
    return dict(archive=idss.ARCHIVE, lines=results)


def adjust(result, evidence):
    if "sales" in evidence:
        pipeline = sales(evidence["sales"])
        require(
            all(result["inputs"][k] == v for k, v in pipeline["calibrated"].items())
        )
        result["engines"]["Company operations"]["backtest"] = pipeline
    if "periods" in evidence:
        forecast = result["engines"]["Financial forecast"]
        report = iq_outcomes.backtest(forecast["inputs"], evidence["periods"])
        require(dt.date.fromisoformat(report["end"]) <= dt.date.today())
        iq_outcomes.adjust(forecast, report)
        forecast["backtest"] = report
    if "payer" in evidence:
        result["engines"]["Payers"]["route_comparison"] = compare_routes(
            evidence["payer"]
        )
    if "clinical" in evidence:
        result["engines"]["Clinical review"]["independent_groups"] = (
            iq_outcomes.comparison(evidence["clinical"])
        )
    return result


def attach(result, evidence=None, archive=None):
    if evidence is not None:
        require(evidence and set(evidence) <= {"sales", "periods", "payer", "clinical"})
        result = adjust(result, evidence)
        result["evidence_digest"] = digest(evidence)
    if archive is not None:
        result["engines"]["Regulatory"]["idss"] = official(archive)
    result.pop("run", None)
    result["run"] = digest(result)
    return result
