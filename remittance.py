"""Review CLP payments and isolate the subset eligible for explicit allocation."""

import hashlib, json, re
from collections import Counter
from decimal import Decimal
from common import require, text


def minor(raw):
    require(
        re.fullmatch(r"-?[0-9]{1,10}(?:\.[0-9]{1,2})?", raw), "Check remittance amount"
    )
    return int(Decimal(raw) * 100)


def compare(s, raw):
    segs = [x.strip().split("*") for x in raw.split("~") if x.strip()]
    require(len(raw) < 2000000 and len(segs) <= 20000, "Split large batches")

    def parts(k):
        return [a for a in segs if a[0] == k]

    st = parts("ST")
    require(
        len(st) == 1 and st[0][1:2] == ["835"], "Review one 835 transaction at a time"
    )
    clp = parts("CLP")
    require(
        0 < len(clp) <= 500 and all(len(x) >= 5 and x[1] for x in clp),
        "Check CLP segments",
    )
    matches = Counter(x[1] for x in clp)
    rows = {r["name"]: r for r in s["items"]}
    values = [minor(x[4]) for x in clp]
    bpr, trn, se = parts("BPR"), parts("TRN"), parts("SE")
    eligible = False
    if (
        len(bpr) == len(trn) == len(se) == 1
        and len(st[0]) >= 3
        and len(se[0]) >= 3
        and len(bpr[0]) >= 5
        and len(trn[0]) >= 4
    ):
        start, end = segs.index(st[0]), segs.index(se[0])
        eligible = (
            se[0][2] == st[0][2]
            and se[0][1] == str(end - start + 1)
            and all(start < segs.index(x) < end for x in clp + bpr + trn)
            and all(x > 0 for x in values)
            and all(x[2] in ("1", "2", "3") for x in clp)
            and all(v == 1 for v in matches.values())
            and not parts("PLB")
            and not parts("CUR")
            and bpr[0][3] == "C"
            and bpr[0][4] in ("ACH", "CHK")
            and minor(bpr[0][2]) == sum(values)
            and bool(trn[0][2].strip() and trn[0][3].strip())
        )
    results = []
    for x, value in zip(clp, values):
        ref = x[1]
        r = rows.get(ref)
        item = dict(claim=ref, paid_cents=value)
        if not r:
            status = "unmatched"
        elif (
            matches[ref] != 1
            or value <= 0
            or x[2] not in ("1", "2", "3")
            or r["state"] == "Closed"
        ):
            status = "manual exception"
        elif value > r["amount"] - r["paid"]:
            status = "exceeds disputed balance"
        elif eligible:
            token = hashlib.sha256(json.dumps([*trn[0][2:4], ref]).encode()).hexdigest()
            item.update(
                receipt="835-" + token,
                trace=trn[0][2],
                allocation_group=hashlib.sha256(
                    json.dumps(trn[0][2:4]).encode()
                ).hexdigest(),
            )
            status = (
                "already recorded"
                if item["receipt"] in r["receipts"]
                else "verify payment allocation"
            )
        else:
            status = "review only • verify transaction controls and balance"
        results.append(dict(item, review=status))
    return results


def allocate(s, r, p):
    line = next(
        (
            x
            for x in s.get("remittance", [])
            if x["claim"] == r["name"]
            and x.get("receipt")
            and x["review"] == "verify payment allocation"
        ),
        None,
    )
    require(
        line and text(p, "trace") == line["trace"] and p.get("check") == "Verified",
        "Verify original payment trace, payer and deposited amount",
    )
    value = line["paid_cents"]
    return (
        dict(id=r["id"], ref=line["receipt"], amount=f"{value//100}.{value%100:02}"),
        line,
    )
