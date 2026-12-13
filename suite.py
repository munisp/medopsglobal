"""Tenant-local Recover, Audit and Prevent workflows. Amounts are integer cents."""

import datetime as dt
import os, json, re, math
from collections import defaultdict, Counter
from common import text, require, cents, date, uid, find, money
import domain, payer, contracts, assurance, specialties, practice

ADMIN = (
    practice.ACTIONS
    | specialties.ADMIN
    | {
        "policy_review",
        "publish_rule",
        "audit_open",
        "fee_terms",
        "fee_issue",
        "follow_schedule",
        "auth_send",
        "auth_review",
        "auth_retry",
        "auth_cancel",
        "auth_resolve",
        "audit_refresh",
    }
)
ACTIONS = (
    ADMIN
    | specialties.ACTIONS
    | {
        "screen",
        "audit_batch",
        "team_appeal",
        "auth_record",
        "outcome",
        "rescreen",
    }
)
PLANS = {
    "Starter": (499, 1500),
    "Professional": (1500, 1200),
    "Growth": (5000, 1000),
    "Enterprise": (15000, 700),
    "Strategic": (None, None),
}


def amount(p, k):
    return 0 if text(p, k) in ("0", "0.00", "0.0") else cents(p, k)


def code(p):
    c = text(p, "procedure", 12).upper()
    require(re.fullmatch("[A-Z0-9]+", c), "Use a single procedure identifier")
    return c


def units(p):
    n = int(text(p, "units", 5))
    require(1 <= n <= 10000, "Check units")
    return n


def rule(s, r):
    return next(
        (
            x
            for x in reversed(s.get("rules", []))
            if x["payer"] == r["payer"]
            and x["procedure"] == r["procedure"]
            and x["start"] <= r["service"] <= x["end"]
        ),
        None,
    )


def risk(s, r, t):
    # Smoothed categorical naive Bayes. Only use previously adjudicated services.
    fields = (
        "payer",
        "procedure",
        "specialty",
        "eligibility",
        "records",
        "auth_at_screen",
    )
    prior = [
        a
        for a in s.get("screens", [])
        if a.get("outcome") and a["id"] != r["id"] and a["decided"] < str(t)
    ]
    groups = [[a for a in prior if a["outcome"] == y] for y in ("Paid", "Denied")]
    if min(map(len, groups)) < 10:
        return None
    odds = math.log((len(groups[1]) + 1) / (len(groups[0]) + 1))
    drivers = []
    for key in fields:
        k = len({a[key] for a in prior} | {r[key]})
        left, right = [
            (1 + sum(a[key] == r[key] for a in g)) / (len(g) + k) for g in groups
        ]
        odds += math.log(right / left)
        if right > left:
            drivers.append((right / left, key))
    return dict(
        score=round(100 / (1 + math.exp(-odds))),
        samples=len(prior),
        drivers=[k for _, k in sorted(drivers, reverse=True)[:3]],
    )


def evaluate(s, r, t):
    policy = rule(s, r)
    flags = []
    if not policy:
        flags.append("Verify payer policy")
    else:
        if r["units"] > policy["limit"]:
            flags.append("Units above policy threshold")
        if policy["auth"] == "Required" and not (
            r.get("decision") == "Approved"
            and r.get("valid_from", "") <= r["service"] <= r.get("valid_until", "")
            and r.get("approved_units", 0) >= r["units"]
        ):
            flags.append("Authorization missing or outside approved scope")
        if r.get("policy") != policy["id"]:
            flags.append("Policy changed since review")
    if r["eligibility"] != "Verified":
        flags.append("Verify eligibility")
    if r["records"] != "Complete":
        flags.append("Collect documentation")
    if r.get("decision") == "Denied":
        flags.append("Authorization denied")
    if r.get("risk") and r["risk"]["score"] >= 70:
        flags.append("Elevated historical risk")
    return flags


def fee(s, r):
    terms = r.get("terms")
    if not terms:
        return 0
    verified = sum(
        x["cents"]
        for x in r.get("postings", [])
        if x.get("bank_verified")
        and not x.get("reversed")
        and x.get("agreement") == terms["id"]
    )
    return (max(0, verified - terms["baseline"]) * terms["bps"] + 5000) // 10000


def tick(s, t, tenant, enabled):
    enabled = enabled and not s.get("paused")
    changed = False
    for r in s["items"]:
        f = r.get("follow")
        if not f or r["state"] == "Closed":
            continue
        if f["next"] <= str(t) and not f.get("alert"):
            f["alert"] = True
            changed = True
        if (
            enabled
            and f.get("auto")
            and f["next"] <= str(t) <= f["until"]
            and r["state"] == "Filed"
            and payer.configured(tenant)
            and not payer.pending(r)
            and f["remaining"] > 0
            and f["destination"] == os.environ.get("PAYER_URL")
            and os.getenv("MEDOPS_STATUS") == "enabled"
        ):
            payer.queue(
                r,
                "status",
                dict(check="Authorized", reference=f["reference"]),
                t,
                f["actor"],
            )
            f.update(
                next=str(t + dt.timedelta(days=f["days"])),
                remaining=f["remaining"] - 1,
                alert=False,
            )
            changed = True
    return changed


def apply(s, a, p, t, actor, tenant, live, *, reviewed=False):
    if a in practice.ACTIONS:
        return practice.apply(s, a, p, t, actor, live)
    if a in specialties.ACTIONS:
        return specialties.apply(s, a, p, t, actor, tenant, live)
    today = str(t)
    if a == "policy_review":
        x = find(s.get("proposals", []), p)
        require(x["actor"] == "feed" and text(p, "result") in ("Publish", "Reject"))
        if p["result"] == "Publish":
            require(
                not any(
                    (z["payer"], z["procedure"], z["version"])
                    == (x["payer"], x["procedure"], x["version"])
                    for z in s.get("rules", [])
                ),
                "Version already published",
            )
            s.setdefault("rules", []).append(dict(x, actor=actor))
        x.update(result=p["result"], actor=actor, reviewed=today)
        return
    if a == "publish_rule":
        start, end = date(p, "start"), date(p, "end")
        require(start <= end)
        auth = text(p, "auth")
        require(auth in ("Required", "Optional"))
        entry = dict(
            id=uid(),
            payer=text(p, "payer"),
            procedure=code(p),
            rate=cents(p, "rate") if p.get("method") != "Percent" else 0,
            **contracts.terms(p),
            limit=units(p),
            start=str(start),
            end=str(end),
            auth=auth,
            source=text(p, "source"),
            version=text(p, "version"),
            actor=actor,
        )
        rules = s.setdefault("rules", [])
        require(
            not any(
                (x["payer"], x["procedure"], x["version"])
                == (entry["payer"], entry["procedure"], entry["version"])
                for x in rules
            ),
            "Duplicate policy version",
        )
        rules.append(entry)
        return
    if a == "screen":
        screens = s.setdefault("screens", [])
        name = text(p, "name")
        require(not any(x["name"] == name for x in screens), "Duplicate service")
        r = dict(
            id=uid(),
            name=name,
            payer=text(p, "payer"),
            procedure=code(p),
            service=str(date(p, "service")),
            specialty=specialties.specialty(text(p, "specialty")),
            units=units(p),
            eligibility=text(p, "eligibility"),
            records=text(p, "records"),
            state="Investigate",
            author=actor,
            decision="Unverified",
        )
        require(
            r["eligibility"] in ("Verified", "Unknown", "Inactive")
            and r["records"] in ("Complete", "Missing")
        )
        screens.append(r)
    if a in (
        "screen",
        "rescreen",
        "outcome",
        "auth_send",
        "auth_retry",
        "auth_cancel",
        "auth_record",
        "auth_review",
        "auth_resolve",
    ):
        if a != "screen":
            r = find(s.get("screens", []), p)
        require(not r.get("outcome"), "Adjudicated record is locked")
        if a == "auth_resolve":
            payer.update(
                r,
                dict(
                    p, action="resolve", request=r["requests"][-1]["id"], reviewer=actor
                ),
                dt.datetime.now(dt.timezone.utc),
            )
            return
        if a == "auth_retry" or a == "auth_cancel":
            payer.update(
                r,
                dict(
                    action="recheck" if a == "auth_retry" else "cancel",
                    request=r["requests"][-1]["id"],
                ),
                dt.datetime.now(dt.timezone.utc),
            )
            return
        require(not payer.pending(r), "Resolve outstanding partner request")
        policy = rule(s, r)
        if a == "outcome":
            require(r["service"] <= today and p["outcome"] in ("Paid", "Denied"))
            r.update(outcome=p["outcome"], decided=today, eob=text(p, "eob"))
        elif a == "auth_send":
            require(
                live
                and payer.configured(tenant)
                and os.getenv("MEDOPS_AUTH") == "enabled",
                "Enable an approved authorization partner",
            )
            require(
                policy
                and policy["id"] == r["policy"]
                and policy["auth"] == "Required"
                and r["decision"] in ("Unverified", "Request rejected")
                and r["service"] >= today
            )
            require(
                actor != r["author"]
                and r["eligibility"] == "Verified"
                and r["records"] == "Complete",
                "Independent approval and complete records required",
            )
            payer.queue(r, "authorization", p, t, actor)
        elif a == "auth_record":
            require(p["decision"] in ("Approved", "Denied"))
            lo, hi = date(p, "start"), date(p, "end")
            require(lo <= hi)
            r.update(
                decision="Review",
                proposed=dict(
                    decision=p["decision"],
                    reference=text(p, "reference"),
                    valid_from=str(lo),
                    valid_until=str(hi),
                    approved_units=units(p) if p["decision"] == "Approved" else 0,
                    actor=actor,
                ),
            )
        elif a == "auth_review":
            evidence = r.get("proposed")
            require(
                evidence
                and (not live or actor != evidence["actor"])
                and text(p, "check") == "Verified",
                "Independent review required",
            )
            r.update(**evidence, reviewer=actor)
            del r["proposed"]
        else:
            if a == "rescreen":
                require(
                    p["eligibility"] in ("Verified", "Unknown", "Inactive")
                    and p["records"] in ("Complete", "Missing")
                )
                r.update(eligibility=p["eligibility"], records=p["records"])
            r.update(
                policy=policy["id"] if policy else None,
                auth_at_screen=r["decision"],
                assessed=today,
            )
            r["risk"] = risk(s, r, t)
            assurance.forecast(s, r, t)
        return
    if a == "audit_batch":
        data = json.loads(text(p, "batch", 300000))
        require(
            isinstance(data, list) and 0 < len(data) <= 500,
            "Supply 1 to 500 service lines",
        )
        audits = s.setdefault("audits", [])
        seen = {x["name"] for x in audits}
        pending = []
        for line in data:
            require(isinstance(line, dict))
            row = dict(
                id=uid(),
                name=text(line, "name"),
                payer=text(line, "payer"),
                factors=line["factors"] if reviewed else {},
                specialty=specialties.specialty(line.get("specialty", "Unclassified")),
                procedure=code(line),
                service=str(date(line, "service")),
                units=units(line),
                paid=amount(line, "paid"),
                responsibility=amount(line, "responsibility"),
                other=amount(line, "other"),
                balance=amount(line, "balance"),
                encounter=text(line, "encounter") if line.get("encounter") else "",
                charge=cents(line, "charge") if line.get("charge") else None,
                author=actor,
            )
            require(
                row["name"] not in seen and row["service"] <= today,
                "Duplicate line or future service",
            )
            seen.add(row["name"])
            pending.append(row)
        contracts.batch(pending, audits, lambda r: rule(s, r))
        audits.extend(pending)
        return
    if a == "audit_refresh":
        item = find(s.get("audits", []), p)
        require(not item.get("claim"), "Review changes on the open claim")
        contracts.refresh(s, item, actor, lambda r: rule(s, r))
        return
    if a == "audit_open":
        item = find(s.get("audits", []), p)
        require(
            item["gap"]
            and not item.get("claim")
            and not contracts.stale(s, item, lambda r: rule(s, r)),
            "Check variance and current contract version",
        )
        require(
            text(p, "check") == "Verified" and (not live or actor != item["author"]),
            "Independent review required",
        )
        domain.apply(
            s,
            "new",
            dict(
                p,
                name=item["name"],
                payer=item["payer"],
                specialty=item.get("specialty", "Unclassified"),
                reason="Underpayment",
                amount=f'{item["gap"]/100:.2f}',
            ),
            t,
        )
        claim = s["items"][-1]
        item.update(claim=claim["id"], reviewer=actor)
        claim["audit"] = item["id"]
        for k in ("episode", "visit", "profile"):
            if k in item:
                claim[k] = item[k]
        return
    r = find(s["items"], p)
    require(not payer.pending(r), "Reconcile pending request first")
    if a == "team_appeal":
        from specialist import appeal_sections

        import chart_intelligence

        chart_intelligence.guard(s, r["id"])
        facts = appeal_sections(r, p)
        for chart in s.get("charts", []):
            if chart["case"] == r["id"] and chart["state"] == "Verified":
                facts.append(
                    (
                        "Chart review",
                        "Service "
                        + chart["service"]
                        + " / evidence digest "
                        + chart["digest"],
                    )
                )
        if r.get("specialty", "Unclassified") != "Unclassified":
            facts.append(("Service specialty", r["specialty"]))
        if "profile" in r:
            cfg = find(s["profiles"], {"id": r["profile"]})
            facts.append(("Rule reference", cfg["source"] + " / " + cfg["version"]))
        if r.get("audit"):
            x = find(s["audits"], {"id": r["audit"]})
            require(
                not contracts.stale(s, x, lambda z: rule(s, z)),
                "Contract changed. Reconcile before appeal.",
            )
            facts.append(
                (
                    "Contract",
                    f'{x["source"]} • expected {money(x["expected"])} • remitted {money(x["paid"])} • responsibility {money(x["responsibility"])} • other offsets {money(x["other"])}',
                )
            )
        domain.apply(
            s,
            "prepare",
            dict(id=r["id"], proof="\n".join(k + " — " + v for k, v in facts)),
            t,
        )
        r["team"] = True
        if actor not in r.setdefault("authors", []):
            r["authors"].append(actor)
    elif a == "follow_schedule":
        days = int(text(p, "days"))
        require(1 <= days <= 30 and r["state"] != "Closed")
        auto = text(p, "mode") == "Automatic"
        require(
            not auto
            or (
                live
                and r["state"] == "Filed"
                and payer.configured(tenant)
                and os.getenv("MEDOPS_STATUS") == "enabled"
                and p.get("check") == "Authorized"
            ),
            "Automatic follow-up needs a filed claim and enabled partner",
        )
        r["follow"] = dict(
            next=str(t + dt.timedelta(days=days)),
            days=days,
            until=str(t + dt.timedelta(days=90)),
            auto=auto,
            reference=text(p, "reference"),
            remaining=12,
            actor=actor,
            destination=os.getenv("PAYER_URL") if auto else "",
        )
    elif a == "fee_terms":
        require(
            not r.get("terms") and not r.get("postings") and r["state"] != "Closed",
            "Set terms before recovery",
        )
        plan = text(p, "plan")
        require(plan in PLANS)
        bps = PLANS[plan][1] or int(text(p, "bps"))
        require(500 <= bps <= 1500 and (plan != "Strategic" or bps <= 700))
        baseline = amount(p, "baseline")
        require(baseline <= r["amount"])
        r["terms"] = dict(
            id=uid(),
            plan=plan,
            bps=bps,
            baseline=baseline,
            contract=text(p, "contract"),
            actor=actor,
        )
    elif a == "fee_issue":
        terms = r["terms"]
        require(
            not live
            or (
                actor != terms["actor"] and os.getenv("MEDOPS_OUTCOME_TENANT") == tenant
            ),
            "Independent review and approved contract required",
        )
        delta = fee(s, r) - sum(x["cents"] for x in r.get("fees", []))
        require(delta and text(p, "check") == "Verified", "No new verified amount")
        r.setdefault("fees", []).append(
            dict(
                id=uid(), day=today, cents=delta, reviewer=actor, agreement=terms["id"]
            )
        )
    else:
        raise ValueError("Unknown suite action")


def dashboard(s, t, tenant):
    cohorts = defaultdict(Counter)
    claims = []
    for r in s["items"]:
        b = cohorts[r["payer"], r["reason"], r.get("specialty", "Unclassified")]
        b.update(
            cases=1,
            disputed=r["amount"],
            recovered=r["paid"],
            closed=int(r["state"] == "Closed"),
        )
        follow = r.get("follow", {})
        claims.append(
            dict(
                id=r["id"],
                name=r["name"],
                specialty=r.get("specialty", "Unclassified"),
                payer=r["payer"],
                reason=r["reason"],
                manual_review=not r.get("visit") and r["state"] == "Review",
                status=r["state"],
                open=r["amount"] - r["paid"],
                owner=r["owner"],
                due=r["due"],
                next=follow.get("next"),
                auto=follow.get("auto"),
                alert=follow.get("next", "9999") <= str(t) and r["state"] != "Closed",
                ehr=r.get("ehr"),
                documents=[d["document"] for d in r.get("documents", [])],
                plan=r.get("terms", {}).get("plan"),
                fee=fee(s, r),
                billed=sum(x["cents"] for x in r.get("fees", [])),
                entries=[
                    {k: x[k] for k in ("id", "day", "cents", "agreement")}
                    for x in r.get("fees", [])
                ],
            )
        )
    screenings = []
    for r in s.get("screens", []):
        x = rule(s, r)
        req = r.get("requests") or [{}]
        screenings.append(
            dict(
                id=r["id"],
                name=r["name"],
                specialty=r.get("specialty", "Unclassified"),
                service=r["service"],
                payer=r["payer"],
                procedure=r["procedure"],
                units=r["units"],
                risk=r["risk"],
                outcome=r.get("outcome"),
                flags=evaluate(s, r, t),
                source=x["source"] if x else "",
                decision=r["decision"],
                proposed=r.get("proposed"),
                request=req[-1].get("state"),
                receipt=req[-1].get("receipt"),
                pending=payer.pending(r),
            )
        )
    return dict(
        practice=practice.dashboard(s, t),
        specialty=specialties.dashboard(s),
        claims=claims,
        screens=screenings,
        proposals=[x for x in s.get("proposals", []) if not x.get("result")],
        rules=[
            {k: v for k, v in r.items() if k != "actor"} for r in s.get("rules", [])
        ],
        audits=[
            dict(
                {k: v for k, v in r.items() if k not in ("author", "reviewer")},
                stale=contracts.stale(s, r, lambda z: rule(s, z)),
            )
            for r in s.get("audits", [])
        ],
        benchmarks=[
            dict(payer=k[0], reason=k[1], specialty=k[2], **v)
            for k, v in sorted(cohorts.items())
        ],
        assurance=assurance.report(s, t),
        integrations=directory(tenant),
        plans=PLANS,
    )


def directory(tenant):
    from specialist import connections

    return list(connections(tenant))


def poll_policies(change):
    from urllib.parse import urlsplit
    import requests, hashlib

    tenant = os.getenv("MEDOPS_POLICY_TENANT")
    if not tenant:
        return
    url = os.environ["MEDOPS_POLICY_URL"]
    parts = urlsplit(url)
    require(
        parts.scheme == "https"
        and parts.hostname
        and not parts.username
        and os.environ["MEDOPS_POLICY_TOKEN"]
    )
    with requests.get(
        url,
        headers={"Authorization": "Bearer " + os.environ["MEDOPS_POLICY_TOKEN"]},
        allow_redirects=False,
        timeout=(4, 10),
        stream=True,
    ) as response:
        require(response.status_code == 200)
        buf = bytearray()
        for chunk in response.iter_content(32768):
            buf.extend(chunk)
            require(len(buf) <= 250000)
    payload = json.loads(buf)
    require(
        payload["tenant"] == tenant
        and isinstance(payload["rules"], list)
        and len(payload["rules"]) <= 100
    )
    profiles = payload.get("profiles", [])
    require(isinstance(profiles, list) and len(profiles) <= 25)
    if not payload["rules"] and not profiles:
        return
    batch = json.dumps(dict(rules=payload["rules"], profiles=profiles), sort_keys=True)
    change(
        tenant,
        "policy-feed",
        "policy_import",
        dict(batch=batch),
        key="policy-" + hashlib.sha256(batch.encode()).hexdigest(),
    )


def ingest(s, p, t):
    batch = json.loads(p["batch"])
    if isinstance(batch, dict):
        for profile in batch["profiles"]:
            proposal = {}
            specialties.add_profile(proposal, profile, "policy-feed")
            entry = proposal["profiles"][0]
            old = next(
                (
                    x
                    for x in s.get("profiles", [])
                    if all(x[k] == entry[k] for k in ("payer", "specialty", "version"))
                ),
                None,
            )
            require(
                not old or old["digest"] == entry["digest"],
                "Specialty version conflict",
            )
            if not old:
                s.setdefault("profiles", []).append(entry)
        batch = batch["rules"]
    pending = s.setdefault("proposals", [])
    for row in batch:
        require(
            isinstance(row, dict)
            and set(row)
            == set("payer procedure version source start end limit auth rate".split())
        )
        proposal = {**row, "units": row["limit"]}
        shadow = {}
        apply(shadow, "publish_rule", proposal, t, "feed", "", False)
        candidate = shadow["rules"][0]
        matches = [
            r
            for r in s.get("rules", []) + pending
            if all(candidate[k] == r[k] for k in ("payer", "procedure", "version"))
        ]
        if matches:
            require(
                all(
                    candidate[k] == matches[0][k]
                    for k in ("source", "start", "end", "limit", "auth", "rate")
                ),
                "Version conflict",
            )
        else:
            pending.append(candidate)


def check_contract(s, p):
    r = next((r for r in s["items"] if r["id"] == p.get("id")), None)
    if r and r.get("audit"):
        x = find(s["audits"], {"id": r["audit"]})
        require(
            not contracts.stale(s, x, lambda z: rule(s, z)),
            "Contract changed. Reconcile case before filing.",
        )
