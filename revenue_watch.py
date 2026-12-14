"""Scheduled offline comparison of signed policy snapshots and adjudicated predictions."""

from collections import defaultdict
import json, os, sys
from pathlib import Path
from datetime import date
from common import require
from cms_v28 import digest
import revenue_portfolio as rp, denial_model
from revenue_api import verify


def compare(old, new, today):
    require(old["tenant"] == new["tenant"] and old["payer"] == new["payer"])
    require(
        rp.number(old["sequence"]) + 1 == rp.number(new["sequence"])
        and new["previous"] == digest(old)
    )
    require(
        rp.day(old["issued"])
        <= rp.day(new["issued"])
        <= rp.day(today)
        < rp.day(new["expires"])
    )
    a, b = [rp.ingest(s["rates"]) for s in (old, new)]
    result = []
    for key in sorted(set(a) | set(b)):
        require(key.split(":")[0] == new["payer"])
        before, after = a.get(key, []), b.get(key, [])
        if before == after:
            continue
        # Merge the two timelines without re-scanning the full contract per date.
        boundaries = {today}
        for row in before + after:
            boundaries.add(row["start"])
            if row["end"] != "9999-12-31":
                boundaries.add(
                    str(date.fromordinal(rp.day(row["end"]).toordinal() + 1))
                )
        left = right = 0
        for when in sorted(d for d in boundaries if d >= today):
            while left < len(before) and before[left]["end"] < when:
                left += 1
            while right < len(after) and after[right]["end"] < when:
                right += 1
            prior = (
                before[left]
                if left < len(before) and before[left]["start"] <= when
                else {}
            )
            nxt = (
                after[right]
                if right < len(after) and after[right]["start"] <= when
                else {}
            )
            fields = [k for k in rp.COLUMNS if prior.get(k) != nxt.get(k)]
            if fields:
                result.append(
                    dict(
                        pair=key,
                        effective=when,
                        fields=fields,
                        withdrawn=not nxt,
                        review=(
                            "Clinical"
                            if set(fields) & {"limit", "authorization", "documents"}
                            else "Contract"
                        ),
                    )
                )
    return dict(
        changes=result,
        snapshot=digest(new),
        candidate_rates_hash=digest(new["rates"]),
        approved=False,
    )


def monitor(model, rows, today):
    groups = defaultdict(list)
    seen = set()
    through = rp.day(model["validation"]["through"])
    for r in rows:
        require(rp.ref(r["id"]) not in seen and type(r["denied"]) is bool)
        seen.add(r["id"])
        require(
            through
            < rp.day(r["observed"])
            < rp.day(r["filed"])
            <= rp.day(r["adjudicated"])
            <= rp.day(today)
        )
        score = denial_model.predict(model, r["payer"], r["specialty"], r["features"])
        groups[(rp.ref(r["payer"]), rp.ref(r["specialty"]))].append(
            (score["probability"], r["denied"])
        )
    require(groups)
    report = []
    for (payer, specialty), pairs in sorted(groups.items()):
        usable = [(p, y) for p, y in pairs if p is not None]
        tp = sum(p >= 0.5 and y for p, y in usable)
        fp = sum(p >= 0.5 and not y for p, y in usable)
        fn = sum(y for p, y in pairs) - tp
        stats = denial_model.metrics(tp, fp, fn, len(pairs))
        error = sum((p - y) ** 2 for p, y in usable) / len(usable) if usable else None
        hold = (
            len(usable) < 100
            or len(usable) != len(pairs)
            or min(sum(y for p, y in usable), sum(not y for p, y in usable)) < 11
            or (stats["precision"] or 0) < 0.90
            or (stats["recall"] or 0) < 0.95
            or error > model["validation"]["brier"] + 0.01
        )
        report.append(
            dict(
                payer=payer,
                specialty=specialty,
                abstained=len(pairs) - len(usable),
                brier=error,
                hold=hold,
                **stats
            )
        )
    return report


if __name__ == "__main__":
    today = str(date.today())
    source = Path(sys.argv[1])
    key = os.environ["MEDOPS_POLICY_AUTHORITY"]
    old, new = [
        verify(json.loads((source / name).read_bytes()), key)
        for name in ("current.json", "candidate.json")
    ]
    require(
        old["tenant"] == os.environ["EDI_TENANT"]
        and new["payer"] == os.environ["EDI_PAYER"]
    )
    result = compare(old, new, today)
    if (source / "outcomes.jsonl").exists():
        model = json.loads((source / "model.json").read_bytes())
        require(digest(model) == old["model_hash"])
        with (source / "outcomes.jsonl").open() as f:
            result["performance"] = monitor(
                model, (json.loads(line) for line in f), today
            )
    print(json.dumps(result, allow_nan=False))
    raise SystemExit(
        2
        if result["changes"] or any(r["hold"] for r in result.get("performance", []))
        else 0
    )
