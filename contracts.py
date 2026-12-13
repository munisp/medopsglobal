"""Explicit contract arithmetic on complete, single-encounter groups."""

from collections import defaultdict
from common import require
import specialties


def terms(p):
    method = p.get("method", "Unit")
    require(method in ("Unit", "Percent", "Case"))
    percent = int(p.get("percent") or "10000")
    secondary = int(p.get("secondary") or "10000")
    require(0 < percent <= 10000 and 0 <= secondary <= 10000)
    require(method == "Percent" or percent == 10000)
    require(method != "Case" or secondary == 10000)
    return dict(method=method, percent=percent, secondary=secondary)


def price(lines, lookup):
    entries = []
    for r in lines:
        x = lookup(r)
        require(x, "Missing contract")
        method = x.get("method", "Unit")
        if method == "Percent":
            require(r.get("charge"), "Percent contracts require billed charge")
            base = (r["charge"] * x["percent"] + 5000) // 10000
        elif method == "Case":
            base = x["rate"]
        else:
            base = x["rate"] * r["units"]
        if method == "Case" or x.get("secondary", 10000) != 10000:
            require(r.get("encounter"), "Include all encounter lines together")
        entries.append((base, r, x))
    entries.sort(key=lambda a: (-a[0], a[1]["name"]))
    case = any(x.get("method") == "Case" for _, _, x in entries)
    if case:
        require(
            len({x["id"] for _, _, x in entries}) == 1,
            "Use one case contract for the entire encounter",
        )
    primary = max(
        entries, key=lambda e: e[1].get("factors", {}).get("expense_cents", 0)
    )[1]
    for i, (base, r, x) in enumerate(entries):
        factor = 10000 if i == 0 else (0 if case else x.get("secondary", 10000))
        allowed = (base * factor + 5000) // 10000
        adj = r.get("factors", {})
        if adj:
            require(not case, "Case adjustment requires independent review")
        if "expense_cents" in adj:
            component = adj["expense_cents"]
            require(
                x.get("method", "Unit") == "Unit"
                and component <= x["rate"]
                and x.get("secondary", 10000) == 10000,
                "Verify component contract before repricing",
            )
            reduced = r["units"] - int(r is primary)
            allowed -= reduced * (
                component - (component * adj["subsequent_expense_bps"] + 5000) // 10000
            )
        for key in ("bilateral_bps", "assistant_bps"):
            if key in adj:
                allowed = (allowed * adj[key] + 5000) // 10000
        r.update(
            base=base,
            factor=factor,
            expected=allowed,
            contract=x["id"],
            source=x["source"],
            method=x.get("method", "Unit"),
        )
    # Avoid claiming a shortfall where payment was distributed to another line.
    offsets = sum(r["paid"] + r["responsibility"] + r["other"] for r in lines)
    gap = max(0, sum(r["expected"] for r in lines) - offsets)
    for _, r, _ in entries:
        r["gap"] = min(
            gap, max(0, r["expected"] - r["paid"] - r["responsibility"] - r["other"])
        )
        gap -= r["gap"]


def batch(pending, existing, lookup):
    groups = defaultdict(list)
    prior = {r.get("encounter") for r in existing if r.get("encounter")}
    for r in pending:
        key = r.get("encounter")
        require(not key or key not in prior, "Encounter already priced")
        groups[(bool(key), key or r["id"])].append(r)
    for lines in groups.values():
        require(
            len({(r["payer"], r["service"], r.get("specialty")) for r in lines}) == 1,
            "Check encounter payer and date",
        )
        price(lines, lookup)


def group(s, x):
    if not x.get("encounter"):
        return [x]
    return [r for r in s["audits"] if r.get("encounter") == x["encounter"]]


def stale(s, x, lookup):
    return any(
        not specialties.current(s, r)
        or not lookup(r)
        or lookup(r)["id"] != r["contract"]
        for r in group(s, x)
    )


def refresh(s, item, actor, lookup):
    lines = group(s, item)
    require(
        not any(r.get("claim") for r in lines), "Review linked claims before repricing"
    )
    require(
        all(specialties.current(s, r) for r in lines),
        "Specialty rules changed. Escalate for revalidation.",
    )
    require(stale(s, item, lookup))
    for row in lines:
        row.setdefault("prior", []).append(row["contract"])
        row["author"] = actor
    price(lines, lookup)
