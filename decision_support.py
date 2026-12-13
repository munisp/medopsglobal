"""Administrative review suggestions. No claim mutations or automatic monetary decisions."""

from collections import Counter, defaultdict
import math, statistics, os, datetime as dt, re, json
from flask import request, abort, jsonify
import recovery_models as models, model_router, readiness_ai as releases
from common import require, find


def scan(items, day, model=None):
    active = [c for c in items if c["state"] != "Closed"]
    by_group = defaultdict(list)
    pairs = defaultdict(list)
    owners = Counter()
    latest = Counter()
    older = Counter()
    for c in items:
        by_group[c["payer"], c["specialty"]].append(c["amount"])
        pairs[c["payer"].casefold(), c["amount"], c["reason"], c["due"]].append(c)
        if c.get("opened"):
            age = (day - dt.date.fromisoformat(c["opened"])).days
            if 0 <= age < 60:
                (latest if age < 30 else older)[c["reason"]] += 1
    limits = {}
    for key, amounts in by_group.items():
        if len(amounts) < 10:
            continue
        median = statistics.median(amounts)
        limits[key] = median, max(
            1, statistics.median(abs(v - median) for v in amounts), median * 0.05
        )
    duplicates = set()
    for group in pairs.values():
        if len(group) < 2:
            continue
        prefixes = Counter(
            re.sub(r"[^A-Z0-9]", "", c["name"].upper())[:-1] for c in group
        )
        for c in group:
            key = re.sub(r"[^A-Z0-9]", "", c["name"].upper())[:-1]
            if len(key) >= 3 and prefixes[key] > 1:
                duplicates.add(c["id"])
    rows = []
    for c in active:
        days = (dt.date.fromisoformat(c["due"]) - day).days
        weight = 1 + int(days <= 3) + int(c["state"] == "Review")
        owners[c["owner"]] += weight
        flags = []
        if c["id"] in duplicates:
            flags.append("Possible duplicate reference")
        limit = limits.get((c["payer"], c["specialty"]))
        if limit and abs(c["amount"] - limit[0]) * 0.67449 / limit[1] >= 3.5:
            flags.append("Unusual disputed amount")
        row = dict(
            id=c["id"],
            name=c["name"],
            owner=c["owner"],
            flags=flags,
            weight=weight,
            deadline=days,
        )
        if model:
            try:
                chance, part, delay = models.predict(model, models.features(c, day))
                row.update(
                    chance=round(100 * chance, 1),
                    cents=round((c["amount"] - c["paid"]) * min(chance, part)),
                    days=round(delay * 90),
                )
            except (KeyError, ValueError, TypeError, OverflowError):
                pass
        rows.append(row)
    moves = []
    before = dict(owners)
    for r in sorted(rows, key=lambda r: -r["weight"]):
        if len(moves) >= 20:
            break
        if r["deadline"] <= 3:
            continue
        low = min(owners, key=owners.get)
        high = r["owner"]
        if owners[high] - owners[low] > r["weight"]:
            owners[high] -= r["weight"]
            owners[low] += r["weight"]
            moves.append(dict(id=r["id"], name=r["name"], target=low))
    shifts = []
    if min(sum(latest.values()), sum(older.values())) >= 30:
        for reason in set(latest) | set(older):
            a, b = sum(latest.values()), sum(older.values())
            diff = latest[reason] / a - older[reason] / b
            pooled = (latest[reason] + older[reason]) / (a + b)
            se = math.sqrt(pooled * (1 - pooled) * (1 / a + 1 / b))
            if se and abs(diff) >= 0.1 and abs(diff) >= 2 * se:
                shifts.append(dict(reason=reason, change=round(100 * diff, 1)))
    return dict(
        rows=sorted(
            rows,
            key=lambda r: (
                r["deadline"] > 3,
                -len(r["flags"]),
                -r.get("cents", 0),
                r["deadline"],
            ),
        )[:100],
        moves=moves[:20],
        before=before,
        after=dict(owners),
        shifts=shifts,
        recent=sum(latest.values()),
        prior=sum(older.values()),
        size=len(rows),
    )


def install(app, db, identity, change, today, products):
    def staff():
        tenant, actor, roles = identity()
        if "Revenue" not in products(tenant):
            abort(403)
        s, n = change(tenant, actor)
        return tenant, actor, roles, s, n

    @app.get("/decision-support")
    def report():
        tenant, _, roles, s, n = staff()
        model = models.load(tenant, today())
        out = scan(s["items"], today(), model)
        out.update(
            rev=n,
            forecast=models.assess(s["items"], today()),
            models=model_router.routes(),
            evaluation=(
                {k: model[k] for k in ("holdout", "split", "baseline", "scores")}
                if model
                else None
            ),
        )
        if "admin" in roles and "Risk" in products(tenant):
            try:
                data = releases.signed("residential", tenant, today())
                out["geography"] = releases.geography(
                    data,
                    {
                        p["fingerprint"]: len(p["members"])
                        for p in s.get("populations", [])
                        if p.get("reviewer")
                    },
                )
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        return jsonify(out)

    @app.post("/evidence-plan")
    def plan():
        tenant, actor, roles, s, n = staff()
        if not set(roles) & {"admin", "operator"}:
            abort(403)
        try:
            p = request.get_json()
            c = find(s["items"], p)
            result = model_router.evidence(c)
            with db() as q:
                q(
                    "INSERT INTO advice_log VALUES(?,?,?,?,?,?)",
                    (tenant, actor, c["id"], n, str(today()), json.dumps(result)),
                )
            return jsonify(result)
        except (KeyError, TypeError, AttributeError, ValueError):
            abort(400)
