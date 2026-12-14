"""Reprice approved contract extracts and measure recoveries. Money is integer cents."""

import csv, io, re
from collections import defaultdict, Counter
from datetime import date, timedelta
import contracts, iq_outcomes, pilot_scorecard
from cms_v28 import digest
from common import require


def ref(x):
    require(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", x))
    return x


def number(x, low=0, high=10**12):
    require(type(x) is int and low <= x <= high)
    return x


def day(x):
    d = date.fromisoformat(x)
    require(d.isoformat() == x)
    return d


COLUMNS = "payer code start end source method rate percent secondary authorization limit filing_days documents".split()


def ingest(raw):
    reader = csv.DictReader(io.StringIO(raw), strict=True)
    require(reader.fieldnames == COLUMNS)
    rules = []
    for row in reader:
        require(set(row) == set(COLUMNS))
        for k in ("payer", "code", "source"):
            ref(row[k])
        require(day(row["start"]) <= day(row["end"]))
        for k in ("rate", "percent", "secondary", "limit", "filing_days"):
            row[k] = number(int(row[k]))
        number(row["limit"], 1, 10000)
        number(row["filing_days"], 1, 3650)
        require(row["authorization"] in ("yes", "no"))
        row["authorization"] = row["authorization"] == "yes"
        row["documents"] = [ref(x) for x in row["documents"].split()]
        require(len(row["documents"]) == len(set(row["documents"])))
        number(row["percent"], 1, 10000)
        row.update(contracts.terms(row))
        require(row["method"] == "Percent" or row["rate"] > 0)
        row["id"] = digest(row)
        rules.append(row)
    require(0 < len(rules) <= 10000)
    return index(rules)


def index(rules):
    out = defaultdict(list)
    for r in sorted(rules, key=lambda r: r["start"]):
        key = r["payer"] + ":" + r["code"]
        require(not out[key] or out[key][-1]["end"] < r["start"], "Ambiguous policy")
        out[key].append(r)
    return dict(out)


def match(book, payer, code, service):
    day(service)
    found = [
        x
        for x in book.get(ref(payer) + ":" + ref(code), [])
        if x["start"] <= service <= x["end"]
    ]
    require(len(found) == 1, "No unique effective contract")
    return found[0]


def changes(old, new, when):
    result = []
    for key in sorted(set(old) | set(new)):

        def active(book):
            return next(
                (r for r in book.get(key, []) if r["start"] <= when <= r["end"]), {}
            )

        before, after = active(old), active(new)
        delta = [k for k in COLUMNS if before.get(k) != after.get(k)]
        if delta:
            result.append(
                dict(
                    pair=key,
                    fields=delta,
                    prior=before.get("id"),
                    current=after.get("id"),
                )
            )
    return result


def reprice(book, encounter, uplift=0):
    number(uplift, -10000, 10000)
    lines = []
    for i, line in enumerate(encounter["lines"]):
        r = dict(
            name=str(i),
            encounter=ref(encounter["id"]),
            code=ref(line["code"]),
            units=number(line["units"], 1, 10000),
            charge=number(line["charge"], 1),
        )
        for k in ("paid", "responsibility", "other"):
            r[k] = number(line[k])
        lines.append(r)
    require(0 < len(lines) <= 50)
    contracts.price(
        lines,
        lambda r: match(book, encounter["payer"], r["code"], encounter["service"]),
    )
    allowed = sum(x["expected"] for x in lines)
    return dict(
        allowed=allowed,
        gap=sum(x["gap"] for x in lines),
        proposal=(allowed * (10000 + uplift) + 5000) // 10000,
        lines=lines,
    )


def portfolio(book, encounters, as_of, uplift=0, cost=0, success=5000):
    number(cost)
    number(success, 0, 10000)
    groups = defaultdict(Counter)
    queue = []
    seen = set()
    for r in encounters:
        key = tuple(ref(r[k]) for k in ("site", "ehr", "id"))
        require(key not in seen and day(r["service"]) <= day(as_of))
        seen.add(key)
        calc = reprice(book, r, uplift)
        value = calc["gap"]
        deadline = day(r["service"]) + timedelta(
            days=min(
                match(book, r["payer"], x["code"], r["service"])["filing_days"]
                for x in r["lines"]
            )
        )
        days = (deadline - day(as_of)).days
        net = (value * success + 5000) // 10000 - cost
        cash = sum(x["paid"] for x in calc["lines"])
        bucket = groups[key[:2]]
        bucket.update(
            encounters=1,
            allowed=calc["allowed"],
            gap=value,
            paid=cash,
            expired=value if days < 0 else 0,
            delta=calc["proposal"] - calc["allowed"],
            overpaid=max(
                0,
                sum(x["paid"] + x["other"] + x["responsibility"] for x in calc["lines"])
                - calc["allowed"],
            ),
        )
        if value:
            queue.append(
                dict(
                    site=key[0],
                    ehr=key[1],
                    id=key[2],
                    payer=r["payer"],
                    gap=value,
                    days=days,
                    contribution=net,
                    action=(
                        "Deadline review"
                        if days < 0
                        else "Cost review" if net <= 0 else "Verify appeal"
                    ),
                )
            )
    require(seen)
    totals = Counter()
    for row in groups.values():
        totals.update(row)
    return dict(
        sites=[dict(site=a, ehr=b, **v) for (a, b), v in sorted(groups.items())],
        totals=dict(totals),
        queue=sorted(
            queue,
            key=lambda x: (
                x["days"] < 0,
                x["days"] > 3,
                -x["contribution"],
                x["days"],
                x["id"],
            ),
        ),
    )


def assign(queue, staff):
    left = {ref(k): number(v) for k, v in staff.items()}
    result = []
    for job in queue:
        worker = max(sorted(left), key=left.get, default=None)
        if worker and left[worker]:
            left[worker] -= 1
        else:
            worker = None
        result.append(dict(job, owner=worker))
    return result


def estimate(allowed, deductible, coinsurance, copay, remaining, months):
    for x in (allowed, deductible, copay, remaining):
        number(x)
    number(coinsurance, 0, 10000)
    number(months, 1, 36)
    fixed = min(allowed, copay + deductible)
    due = min(remaining, fixed + ((allowed - fixed) * coinsurance + 5000) // 10000)
    n = min(months, due) if due else 1
    amt, extra = divmod(due, n)
    return dict(
        estimated=due,
        installments=[amt + int(i < extra) for i in range(n)] if due else [],
    )


def trends(rows, as_of):
    now = day(as_of)
    groups = defaultdict(lambda: [[0, 0] for _ in range(3)])
    seen = set()
    for r in rows:
        require(ref(r["id"]) not in seen and type(r["denied"]) is bool)
        seen.add(r["id"])
        age = (now - day(r["date"])).days
        require(age >= 0)
        if age < 90:
            pair = groups[ref(r["payer"])][age // 30]
            pair[0] += 1
            pair[1] += int(r["denied"])
    out = []
    for payer, periods in sorted(groups.items()):
        if min(n for n, d in periods) < 30:
            continue
        a, b, c = [d / n for n, d in periods]
        out.append(
            dict(
                payer=payer,
                current=a,
                previous=b,
                next_rate=min(1, max(0, a + (a - c) / 2)),
                policy_review=a - b >= 0.05 and b >= c,
            )
        )
    return out


def evaluate(book, data):
    result = portfolio(
        book,
        data["encounters"],
        data["as_of"],
        data["uplift_bps"],
        data["cost"],
        data["success_bps"],
    )
    result["queue"] = assign(result["queue"], data["capacity"])
    if "ledger" in data:
        result["acquisition"] = acquisition(
            data["encounters"], data["ledger"], data["as_of"]
        )
    result["payer_trends"] = trends(data.get("history", []), data["as_of"])
    if "peers" in data:
        require(
            ref(data["permission"]) and day(data["valid_until"]) >= day(data["as_of"])
        )
        result["peer_groups"] = iq_outcomes.benchmark(data["peers"])
    if "outcomes" in data:
        report = pilot_scorecard.score(data["outcomes"], day(data["as_of"]))
        for item in report["routes"].values():
            if "net_gain_cents" in item:
                item["after_fee"] = item["net_gain_cents"] - number(
                    data["fee_per_route"]
                )
                if item["after_fee"] <= 0:
                    report["decision"] = "HOLD"
        result["pilot"] = report
    return result


def acquisition(encounters, ledger, as_of):
    """Compare performed services with encounter, write-off and secondary ledgers."""
    keys = {(r["site"], r["ehr"], r["id"]): r for r in encounters}
    seen = set()
    exposure = Counter()
    flags = []
    for r in ledger:
        key = tuple(ref(r[k]) for k in ("site", "ehr", "id"))
        require(key not in seen and day(r["service"]) <= day(as_of))
        seen.add(key)
        reasons = []
        billed = keys.get(key)
        if not billed:
            reasons.append("Unbilled encounter")
        else:
            require(billed["service"] == r["service"] and billed["payer"] == r["payer"])
            actual = Counter()
            for line in billed["lines"]:
                actual[line["code"]] += line["units"]
            if any(actual[ref(k)] < number(v, 1) for k, v in r["performed"].items()):
                reasons.append("Missing units")
        ar = number(r["open_balance"])
        age = (day(as_of) - day(r["service"])).days
        exposure[ref(r["payer"])] += ar
        if age > 90 and ar:
            reasons.append("Aged receivable")
        if number(r["writeoff"]) > number(r["approved_writeoff"]):
            reasons.append("Write-off variance")
        if number(r["secondary_pending"]):
            reasons.append("Secondary coverage")
        if reasons:
            flags.append(dict(site=key[0], ehr=key[1], id=key[2], reasons=reasons))
    require(seen)
    total = sum(exposure.values())
    return dict(
        open_balance=total,
        largest_payer_bps=(
            round(10000 * max(exposure.values()) / total) if total else None
        ),
        missing_ledger=len(keys.keys() - seen),
        flags=flags,
    )
