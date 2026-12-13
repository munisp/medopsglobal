"""Staff analytics, claim-scoped portals and escalation workflows."""

import datetime as dt
import os, json, re, uuid, time, hashlib, statistics
from collections import Counter
from flask import abort, request, jsonify
from common import find, require, text, date
import requests
import notifications, model_router, readiness_ai

EXTERNAL = {
    "patient": "Request a callback",
    "provider": "Request documentation review",
    "payer": "Request claim clarification",
}
ADMIN = {"share_claim", "revoke_share", "finish_request", "map_region", "handle_alert"}
ACTIONS = ADMIN | {"escalate", "portal_request"}
STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
GROUPS = ("payer", "owner", "specialty", "reason", "status")
VALUES = ("balance", "count", "fees", "billed")


def init(q):
    q(
        "CREATE TABLE IF NOT EXISTS preferences(tenant TEXT,actor TEXT,body TEXT,PRIMARY KEY(tenant,actor))"
    )
    q("CREATE INDEX IF NOT EXISTS events_timeline ON events(tenant,rev)")
    notifications.init(q)


def trend(items, t):
    # Completed calendar months only. Refunds reduce the period in which they post.
    end = t.year * 12 + t.month - 1
    totals = Counter()
    for c in items:
        for r in c.get("postings", []):
            for key, sign in (("day", 1), ("reversed", -1)):
                if r.get(key):
                    day = dt.date.fromisoformat(r[key])
                    if day <= t:
                        totals[day.year * 12 + day.month - 1] += sign * r["cents"]
    start = max(end - 12, min(totals, default=end))
    months = [
        dict(month=f"{n//12}-{n%12+1:02}", net=totals[n]) for n in range(start, end)
    ]
    forecast = None
    if len(months) >= 6 and sum(i in totals for i in range(end - 6, end)) >= 4:
        amounts = [r["net"] for r in months]
        errors = [
            abs(round(statistics.mean(amounts[i - 3 : i])) - amounts[i])
            for i in range(3, len(amounts))
        ]
        forecast = dict(
            month=t.isoformat()[:7],
            estimate=round(statistics.mean(amounts[-3:])),
            mae=round(statistics.mean(errors)),
            samples=len(errors),
        )
    return dict(months=months, forecast=forecast, current=totals[end])


def live_share(g, actor, role, t):
    return (
        g["subject"] == actor
        and g["role"] == role
        and not g.get("revoked")
        and str(t) < g["expires"]
    )


def apply(s, action, p, actor, t):
    if action == "map_region":
        plan = find(s["populations"], p)
        provider = text(p, "provider")
        require(
            plan.get("reviewer")
            and any(x["provider"] == provider for x in plan["members"])
        )
        region = text(p, "region").upper()
        require(region in STATES)
        s.setdefault("regions", {}).setdefault(plan["id"], {})[provider] = dict(
            region=region, by=actor, source=text(p, "source", 100)
        )
        return
    c = find(s["items"], p)
    if action == "share_claim":
        expiry = date(p, "expires")
        role = text(p, "role")
        subject = text(p, "subject", 180)
        require(
            role in EXTERNAL
            and subject != actor
            and t < expiry <= t + dt.timedelta(days=90)
        )
        require(not any(live_share(g, subject, role, t) for g in c.get("shares", [])))
        c.setdefault("shares", []).append(
            dict(
                id=uuid.uuid4().hex,
                subject=subject,
                role=role,
                expires=str(expiry),
                approved_by=actor,
                authorization=text(p, "authorization", 100),
            )
        )
    elif action == "revoke_share":
        g = find(c["shares"], dict(id=p["share"]))
        require(not g.get("revoked"))
        g.update(revoked=str(t), revoked_by=actor)
    elif action == "portal_request":
        g = find(c["shares"], dict(id=p["share"]))
        require(live_share(g, actor, p["role"], t))
        require(not any(not r.get("completed") for r in g.get("requests", [])))
        g.setdefault("requests", []).append(dict(day=str(t), type=EXTERNAL[g["role"]]))
    elif action == "finish_request":
        g = find(c["shares"], dict(id=p["share"]))
        r = g["requests"][-1]
        require(not r.get("completed"))
        r.update(completed=str(t), reviewer=actor, reference=text(p, "reference", 100))
    elif action == "escalate":
        require(c["state"] != "Closed" and not c.get("escalation", {}).get("active"))
        reason = text(p, "category")
        require(reason in ("Deadline", "Evidence", "Payment", "Supervisor review"))
        c["escalation"] = dict(active=True, reason=reason, by=actor, day=str(t))
    elif action == "handle_alert":
        a = c["escalation"]
        require(a["active"])
        decision = text(p, "decision")
        if decision == "Acknowledge":
            require(not a.get("owner"))
            a.update(owner=actor, acknowledged=str(t))
        else:
            require(decision == "Resolve" and a.get("owner") == actor)
            a.update(active=False, closed=str(t), reference=text(p, "reference", 100))
            c.setdefault("resolved_alerts", []).append(a.copy())


def alert_keys(s):
    keys = set()
    for c in s["items"]:
        if c.get("flag") and c["state"] != "Closed":
            keys.add(c["id"] + "-due-" + c["due"])
        if c.get("escalation", {}).get("active"):
            keys.add(c["id"] + "-escalated")
        for g in c.get("shares", []):
            if any(not x.get("completed") for x in g.get("requests", [])):
                keys.add(g["id"])
    return keys


def geography(plan, regions, minimum):
    counts = Counter()
    for member in plan["members"]:
        location = regions.get(member["provider"], {}).get("region", "Unknown")
        counts[location] += 1
    return [
        {"region": k, "members": v if v >= minimum else None}
        for k, v in sorted(counts.items())
    ]


def panel(s, t, roles, enabled, live):
    admin = "admin" in roles
    data = dict(
        admin=admin,
        trend=trend(s["items"], t),
        alerts=[],
        shares=[],
        regions=[],
        push=os.getenv("MEDOPS_VAPID_PUBLIC", "") if live and admin else "",
    )
    for c in s["items"]:
        a = c.get("escalation")
        if a and a["active"]:
            data["alerts"].append(dict(claim=c["id"], **a))
        if admin:
            for g in c.get("shares", []):
                r = (g.get("requests") or [{}])[-1]
                pending = r.get("type") if not r.get("completed") else None
                valid = live_share(g, g["subject"], g["role"], t)
                if valid or pending:
                    data["shares"].append(
                        dict(
                            claim=c["id"],
                            id=g["id"],
                            role=g["role"],
                            expires=g["expires"],
                            subject=g["subject"],
                            pending=pending,
                            valid=valid,
                        )
                    )
    if admin and "Risk" in enabled:
        for plan in s.get("populations", []):
            if not plan.get("reviewer"):
                continue
            regions = s.get("regions", {}).get(plan["id"], {})
            data["regions"].append(
                dict(
                    id=plan["id"],
                    name=plan["plan"],
                    period=plan["period"],
                    providers=sorted({x["provider"] for x in plan["members"]}),
                    mapping=regions,
                    counts=geography(plan, regions, 11 if live else 1),
                )
            )
    return data


def prefs(value):
    require(
        isinstance(value, dict) and set(value) == {"mode", "group", "cards", "reports"}
    )
    require(
        value["mode"] in ("Revenue", "Clinical", "Quality", "Operations", "Finance")
        and value["group"] in GROUPS
    )
    cards = value["cards"]
    require(
        isinstance(cards, list)
        and 1 <= len(cards) <= 4
        and all(type(n) == int and 0 <= n <= 3 for n in cards)
        and len(set(cards)) == len(cards)
    )
    require(isinstance(value["reports"], list) and len(value["reports"]) <= 20)
    for r in value["reports"]:
        require(
            set(r) == {"name", "group", "measure", "status", "filter"}
            and text(r, "name", 50)
        )
        require(
            r["group"] in GROUPS
            and r["measure"] in VALUES
            and r["status"] in ("All", "Open", "Closed")
            and isinstance(r["filter"], str)
            and len(r["filter"]) <= 100
        )
    return value


def intent(prompt, previous):
    # Only the operator's controlled vocabulary reaches the optional model.
    words = re.findall("[a-z]+", prompt.lower())
    vocabulary = "how many what which compare by group show claims cases count number balance outstanding money amounts fees billed payment owner analyst specialist payer insurer plan status stage specialty reason denial open closed all total instead now".split()
    clean = " ".join(w for w in words if w in vocabulary)
    report = dict(
        group=previous.get("group", "payer"),
        measure=previous.get("measure", "balance"),
        status=previous.get("status", "Open"),
    )
    require(
        report["group"] in GROUPS
        and report["measure"] in VALUES
        and report["status"] in ("All", "Open", "Closed")
    )
    require(
        set(clean.split())
        - set("how what which compare by group show instead now".split()),
        "Ask about claim counts, balances, fees or billed amounts.",
    )
    provider = "Local rules"
    if model_router.routes():
        result, votes = model_router.language_report(clean, report, GROUPS, VALUES)
        if result:
            return dict(
                spec=result,
                source="Consensus · "
                + ", ".join(v["provider"] for v in votes if v["state"] == "agreed"),
            )
        provider = "No majority · local fallback"
    if (
        not model_router.routes()
        and os.getenv("MEDOPS_ANALYTICS_MODEL") == "enabled"
        and os.getenv("MODEL_URL")
    ):
        try:
            url = os.environ["MODEL_URL"].rstrip("/")
            require(url.startswith("https://"))
            chat = os.getenv("MODEL_PROTOCOL") == "chat"
            payload = dict(
                model=os.environ["MODEL_NAME"],
                stream=False,
                messages=[
                    dict(
                        role="system",
                        content="Return only a JSON object selecting group from payer owner specialty reason status, measure from balance count fees billed, status from All Open Closed. Preserve the previous settings for unspecified fields.",
                    ),
                    dict(role="user", content=json.dumps([report, clean])),
                ],
            )
            payload.update(
                {"response_format": {"type": "json_object"}}
                if chat
                else {"format": "json"}
            )
            res = requests.post(
                url + ("/v1/chat/completions" if chat else "/api/chat"),
                json=payload,
                headers=(
                    {"Authorization": "Bearer " + os.environ["MODEL_KEY"]}
                    if os.getenv("MODEL_KEY")
                    else {}
                ),
                timeout=6,
                allow_redirects=False,
            )
            res.raise_for_status()
            body = res.json()
            result = json.loads(
                (body["choices"][0]["message"] if chat else body["message"])["content"]
            )
            require(
                set(result) == set(report)
                and result["group"] in GROUPS
                and result["measure"] in VALUES
                and result["status"] in ("All", "Open", "Closed")
            )
            return dict(spec=result, source="Model-assisted")
        except (ValueError, KeyError, IndexError, TypeError, requests.RequestException):
            provider = "Local fallback"
    for word in clean.split():
        if word in GROUPS:
            report["group"] = word
        if word in ("insurer", "plan", "analyst", "specialist", "denial", "stage"):
            report["group"] = {
                "insurer": "payer",
                "plan": "payer",
                "analyst": "owner",
                "specialist": "owner",
                "denial": "reason",
                "stage": "status",
            }[word]
        if word in ("open", "closed", "all"):
            report["status"] = word.title()
    if set(clean.split()) & {"balance", "money", "amounts", "outstanding"}:
        report["measure"] = "balance"
    elif "fees" in words:
        report["measure"] = "fees"
    elif "billed" in words:
        report["measure"] = "billed"
    elif set(words) & {"count", "many", "cases", "claims", "number"}:
        report["measure"] = "count"
    return dict(spec=report, source=provider)


def install(app, db, staff, external, change, today, enabled):
    @app.get("/live-revision")
    def live_revision():
        tenant, _, _ = staff()
        with db() as q:
            row = q("SELECT rev FROM spaces WHERE tenant=?", (tenant,)).fetchone()
            kafka = q(
                "SELECT MAX(rev) FROM observed WHERE tenant=?", (tenant,)
            ).fetchone()[0]
        return dict(
            revision=row[0] if row else 0,
            observed=kafka,
            broker=bool(os.getenv("KAFKA")),
        )

    @app.route("/layout", methods=["GET", "POST"])
    def layout():
        tenant, actor, _ = staff()
        with db() as q:
            if request.method == "POST":
                try:
                    body = json.dumps(prefs(request.get_json()))
                except (KeyError, ValueError, TypeError, AttributeError):
                    abort(400)
                q(
                    "INSERT INTO preferences VALUES(?,?,?) ON CONFLICT(tenant,actor) DO UPDATE SET body=excluded.body",
                    (tenant, actor, body),
                )
            row = q(
                "SELECT body FROM preferences WHERE tenant=? AND actor=?",
                (tenant, actor),
            ).fetchone()
        return jsonify(json.loads(row[0]) if row else {})

    @app.post("/analytics-intent")
    def analytics_intent():
        tenant, _, _ = staff()
        if "Revenue" not in enabled(tenant):
            abort(403)
        try:
            p = request.get_json()
            return intent(text(p, "question", 300), p.get("previous", {}))
        except (ValueError, KeyError, TypeError, AttributeError):
            return (
                dict(
                    error="Ask about balances, counts, fees or billing by payer, specialty, status, owner or reason."
                ),
                400,
            )

    @app.get("/journey/<claim>")
    def journey(claim):
        tenant, actor, _ = staff()
        if "Revenue" not in enabled(tenant):
            abort(403)
        with db() as q:
            item = q("SELECT body FROM spaces WHERE tenant=?", (tenant,)).fetchone()
            if not item or not any(
                c["id"] == claim for c in json.loads(item[0])["items"]
            ):
                abort(404)
            events = q(
                "SELECT body FROM events WHERE tenant=? ORDER BY rev DESC", (tenant,)
            )
            result = []
            for (raw,) in events:
                event = json.loads(raw)
                if event.get("ref") == claim:
                    result.append({k: event[k] for k in ("at", "action", "rev")})
                    if len(result) == 200:
                        break
        return dict(events=result)

    @app.route("/portal-data/<role>", methods=["GET", "POST"])
    def portal_data(role):
        if role not in EXTERNAL:
            abort(404)
        tenant, actor, roles = external(role)
        if not readiness_ai.registered(tenant, actor, role, today()):
            abort(403)
        if "Revenue" not in enabled(tenant):
            abort(403)
        s, n = change(tenant, actor)
        t = today()
        if request.method == "POST":
            p = request.get_json()
            try:
                share = text(p, "share")
                claim = next(
                    c["id"]
                    for c in s["items"]
                    if any(
                        g["id"] == share and live_share(g, actor, role, t)
                        for g in c.get("shares", [])
                    )
                )
                s, n = change(
                    tenant,
                    actor,
                    "portal_request",
                    dict(id=claim, role=role, share=share),
                    n,
                    request.headers["Idempotency-Key"],
                )
            except (KeyError, StopIteration, TypeError, AttributeError, ValueError):
                abort(403)
        records = []
        for c in s["items"]:
            for g in c.get("shares", []):
                if not live_share(g, actor, role, t):
                    continue
                record = dict(
                    share=g["id"],
                    reference=c["name"],
                    status=c["state"],
                    expires=g["expires"],
                    journey=[
                        dict(day=x["day"], completed=x.get("completed"))
                        for x in g.get("requests", [])
                    ],
                )
                if role != "patient":
                    record.update(reason=c["reason"], due=c["due"])
                if role == "payer":
                    record["disputed"] = c["amount"]
                records.append(record)
        return dict(role=role, records=records, action=EXTERNAL[role])

    notifications.install(app, db, staff)
