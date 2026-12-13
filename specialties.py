"""Versioned specialty review. No payer codes, pricing tables or coverage assumptions."""

from collections import Counter, defaultdict
import hashlib
import json
import re

from common import date, find, require, text, uid

NAMES = ("Physical therapy", "Rehabilitation", "Sports medicine", "Orthopedics")
ADMIN = {
    "claim_review",
    "profile_add",
    "profile_accept",
    "episode_add",
    "visit_accept",
    "visit_return",
}
ACTIONS = ADMIN | {"visit_add"}
DISCIPLINES = {
    NAMES[0]: ("PT",),
    NAMES[1]: ("PT", "OT", "SLP", "IRF"),
    NAMES[2]: ("Sports",),
    NAMES[3]: ("Ortho",),
}
DOCUMENTS = {
    "PT": ["plan", "necessity", "note"],
    "OT": ["plan", "necessity", "note"],
    "SLP": ["plan", "necessity", "note"],
    "IRF": ["admission", "assessment", "team", "discharge", "grouping"],
    "Sports": ["injury", "note"],
    "Ortho": ["operative_or_visit_note", "laterality"],
}
EXTRA = {
    "injection": ["drug", "dose"],
    "ultrasound": ["image", "interpretation"],
    "imaging": ["order", "report"],
    "equipment": ["order", "delivery"],
    "surgery": ["operative_report"],
    "implant": ["implant_log", "invoice"],
    "facility": ["facility_contract"],
    "therapy": [],
    "office": [],
    "inpatient": ["stay_pricing"],
}


def specialty(value):
    require(isinstance(value, str))
    key = value.strip().casefold()
    aliases = {v.casefold(): v for v in NAMES + ("Unclassified",)}
    aliases.update(pt=NAMES[0], rehab=NAMES[1], ortho=NAMES[3])
    require(key in aliases, "Select a supported specialty")
    return aliases[key]


def number(d, key, limit=10000, minimum=0):
    v = d.get(key)
    require(type(v) is int and minimum <= v <= limit, "Check " + key)
    return v


def exact(d, keys):
    require(
        isinstance(d, dict) and set(d) == set(keys.split()), "Expected fields " + keys
    )


def token(v):
    require(
        isinstance(v, str) and re.fullmatch("[A-Z0-9]{1,12}", v), "Check identifier"
    )
    return v


def packet(p):
    obj = json.loads(text(p, "packet", 140000))
    require(isinstance(obj, dict))
    return obj


def profile(s, ep, day):
    return next(
        (
            r
            for r in reversed(s.get("profiles", []))
            if "reviewer" in r
            and r["payer"] == ep["payer"]
            and r["specialty"] == ep["specialty"]
            and r["start"] <= day <= r["end"]
        ),
        None,
    )


def add_profile(s, d, actor):
    exact(d, "specialty payer version start end source timing codes pairs")
    d["specialty"] = specialty(d["specialty"])
    require(d["specialty"] in NAMES and d["timing"] in ("aggregate8", "manual"))
    for key in ("start", "end"):
        d[key] = str(date(d, key))
    require(d["start"] <= d["end"])
    for key in ("payer", "version", "source"):
        d[key] = text(d, key)
    codes = d["codes"]
    require(isinstance(codes, dict) and 0 < len(codes) <= 500)
    for code, spec in codes.items():
        token(code)
        spec.setdefault("pricing", {})
        exact(spec, "kind timed limit modifiers global_days pricing")
        adj = spec["pricing"]
        require(
            isinstance(adj, dict)
            and set(adj)
            <= {
                "assistant_bps",
                "bilateral_bps",
                "expense_cents",
                "subsequent_expense_bps",
            }
        )
        for key in adj:
            number(
                adj,
                key,
                (
                    10000000
                    if key == "expense_cents"
                    else (20000 if key == "bilateral_bps" else 10000)
                ),
            )
        require(("expense_cents" in adj) == ("subsequent_expense_bps" in adj))
        if "expense_cents" in adj:
            require(spec["kind"] == "therapy" and adj["expense_cents"] > 0)
        require(spec["kind"] in EXTRA and type(spec["timed"]) is bool)
        require(not spec["timed"] or spec["kind"] == "therapy")
        number(spec, "limit", minimum=1)
        number(spec, "global_days", 365)
        require(isinstance(spec["modifiers"], list))
        for mod in spec["modifiers"]:
            token(mod)
    require(isinstance(d["pairs"], list))
    for pair in d["pairs"]:
        require(
            isinstance(pair, list)
            and len(pair) == 2
            and pair[0] != pair[1]
            and all(token(k) in codes for k in pair),
            "Check procedure pair",
        )
    profiles = s.setdefault("profiles", [])
    require(
        not any(
            all(x[k] == d[k] for k in ("payer", "specialty", "version"))
            for x in profiles
        ),
        "Duplicate rule version",
    )
    fingerprint = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()
    profiles.append(dict(d, id=uid(), author=actor, digest=fingerprint))


def episode(s, d, actor):
    exact(d, "ref payer specialty start end visits units disciplines coverage")
    d["specialty"] = specialty(d["specialty"])
    for k in ("ref", "payer"):
        d[k] = text(d, k)
    for k in ("start", "end"):
        d[k] = str(date(d, k))
    require(d["start"] <= d["end"] and d["specialty"] in NAMES)
    number(d, "visits", minimum=1)
    number(d, "units", minimum=1)
    require(d["coverage"] in ("Primary", "Secondary", "Workers comp"))
    plans = d["disciplines"]
    require(isinstance(plans, dict) and plans)
    for name, plan in plans.items():
        require(name in DISCIPLINES[d["specialty"]], "Discipline outside specialty")
        exact(plan, "authorization certified_until")
        text(plan, "authorization")
        plan["certified_until"] = str(date(plan, "certified_until"))
    rows = s.setdefault("episodes", [])
    require(not any(r["ref"] == d["ref"] for r in rows), "Duplicate episode")
    rows.append(dict(d, id=uid(), author=actor))


def usage(s, ep):
    visits = [
        v
        for v in s.get("visits", [])
        if v["episode"] == ep["id"] and v["state"] == "Reviewed"
    ]
    return len(visits), sum(v["units"] for v in visits)


def evaluate(s, ep, d):
    """Recompute at review time, including approvals committed since intake."""
    import suite

    exact(d, "ref service discipline records lines")
    day = str(date(d, "service"))
    require(d["service"] == day)
    disc = text(d, "discipline")
    require(disc in ep["disciplines"] and disc == d["discipline"])
    plan = ep["disciplines"][disc]
    records = d["records"]
    require(isinstance(records, dict) and len(records) <= 40)
    for k in records:
        text(records, k)
    cfg = profile(s, ep, day)
    require(cfg, "No approved specialty rules for payer and service date")
    lines = d["lines"]
    require(isinstance(lines, list) and 0 < len(lines) <= 50)
    flags = []
    docs = set(DOCUMENTS[disc])
    if ep["coverage"] == "Secondary":
        docs.update(("primary_eob", "coordination"))
    if ep["coverage"] == "Workers comp":
        docs.update(("injury", "jurisdiction", "carrier", "claim"))
    if not ep["start"] <= day <= ep["end"]:
        flags.append("Outside authorized period")
    if day > plan["certified_until"]:
        flags.append("Expired plan or episode review")
    totals = Counter()
    timed = []
    priced = []
    contracts = []
    for i, line in enumerate(lines, 1):
        exact(
            line,
            "procedure units minutes modifiers assistant bilateral paid responsibility other balance charge",
        )
        code = token(line["procedure"])
        spec = cfg["codes"].get(code)
        require(spec, "Procedure missing from approved specialty rules")
        qty = number(line, "units", minimum=1)
        totals[code] += qty
        minutes = number(line, "minutes", 1440)
        mods = line["modifiers"]
        require(isinstance(mods, list) and len(mods) <= 4)
        require(len(set(token(m) for m in mods)) == len(mods))
        require(type(line["assistant"]) is bool and type(line["bilateral"]) is bool)
        missing = set(spec["modifiers"]) - set(mods)
        if missing:
            flags.append(code + " missing modifiers " + ", ".join(sorted(missing)))
        docs.update(EXTRA[spec["kind"]])
        if disc == "IRF":
            require(
                spec["kind"] == "inpatient", "Use an externally grouped inpatient stay"
            )
        if spec["kind"] == "inpatient":
            require(disc == "IRF" and len(lines) == qty == 1)
        if spec["kind"] == "therapy":
            require(disc in ("PT", "OT", "SLP"))
        if spec["timed"]:
            require(minutes > 0, "Timed line needs minutes")
            timed.append((minutes, qty))
        else:
            require(not minutes, "Exclude untimed minutes")
        if line["assistant"]:
            docs.add("assistant_review")
            if disc in ("PT", "OT"):
                docs.add("assistant_minutes")
                expected = "CQ" if disc == "PT" else "CO"
                if expected not in mods:
                    flags.append(code + " check assistant modifier " + expected)
            elif disc == "Ortho":
                docs.add("assistant_eligibility")
                if not {"80", "81", "82", "AS"}.intersection(mods):
                    flags.append(code + " check surgical assistant modifier")
            else:
                flags.append("Assistant policy requires manual review")
        if line["bilateral"]:
            docs.add("laterality")
            if "50" not in mods:
                flags.append(code + " verify bilateral reporting convention")
        if set(mods) & {"50", "80", "81", "82", "AS", "CQ", "CO", "59", "25"}:
            docs.add("modifier_review")
        if disc == "Ortho":
            docs.add("global_history")
            if "prior_surgery" in records:
                surgery = date(records, "prior_surgery")
                prev = profile(s, ep, str(surgery))
                old = prev and prev["codes"].get(records.get("prior_code"))
                if not old or old["kind"] != "surgery" or surgery > date(d, "service"):
                    flags.append("Verify prior surgical procedure and date")
                elif (date(d, "service") - surgery).days <= old["global_days"]:
                    docs.add("global_exception")
                    if not {"24", "25", "57", "58", "78", "79"}.intersection(mods):
                        flags.append(code + " review possible global period overlap")
        row = dict(
            name=text(d, "ref", 100) + "-" + str(i),
            payer=ep["payer"],
            procedure=code,
            service=day,
            units=str(qty),
            specialty=ep["specialty"],
            encounter=d["ref"],
        )
        for k in ("paid", "responsibility", "other", "balance", "charge"):
            suite.amount(line, k)
            row[k] = line[k]
        if not suite.amount(line, "charge"):
            del row["charge"]
        rule = suite.rule(s, row)
        require(rule, "Publish dated pricing for " + code)
        if disc == "IRF":
            require(
                rule["method"] == "Case",
                "Publish a verified case rate for the externally grouped stay",
            )
        adj = spec["pricing"]
        factors = {}
        for field in ("assistant", "bilateral"):
            if line[field]:
                if field + "_bps" not in adj:
                    flags.append(code + " verify " + field + " contract factor")
                else:
                    factors[field + "_bps"] = adj[field + "_bps"]
        if "expense_cents" in adj:
            require(
                rule["method"] == "Unit"
                and rule["rate"] >= adj["expense_cents"]
                and rule["secondary"] == 10000,
                "Review component rate and avoid duplicate reductions",
            )
            factors.update(
                expense_cents=adj["expense_cents"],
                subsequent_expense_bps=adj["subsequent_expense_bps"],
            )
        if factors:
            require(rule["method"] != "Case", "Check case adjustment contract")
        row["factors"] = factors
        contracts.append(rule["id"])
        if totals[code] > min(spec["limit"], rule["limit"]):
            flags.append(code + " cumulative daily unit edit")
        priced.append(row)
    if timed:
        minutes = sum(m for m, _ in timed)
        allowed = (minutes + 7) // 15
        if cfg["timing"] != "aggregate8":
            flags.append("Manual timed billing policy")
        elif (
            minutes > 1440
            or sum(q for _, q in timed) != allowed
            or any(not m // 15 <= q <= (m + 14) // 15 for m, q in timed)
        ):
            flags.append(
                "Verify timed allocation against " + str(allowed) + " total units"
            )
    for left, right in cfg["pairs"]:
        if left in totals and right in totals:
            flags.append("Review bundled pair " + left + " / " + right)
    visits, units = usage(s, ep)
    if visits + 1 > ep["visits"] or units + sum(totals.values()) > ep["units"]:
        flags.append("Episode benefit exhausted")
    if any(
        v["state"] == "Reviewed"
        and v["episode"] == ep["id"]
        and v["data"]["discipline"] == disc
        and v["data"]["service"] == day
        for v in s.get("visits", [])
    ):
        flags.append("Daily encounter already reviewed")
    flags += ["Missing " + key for key in sorted(docs - records.keys())]
    return dict(
        flags=flags,
        units=sum(totals.values()),
        profile=cfg["id"],
        contracts=contracts,
        priced=priced,
    )


def apply(s, action, p, t, actor, tenant, live):
    import suite

    if action == "claim_review":
        case = find(s["items"], p)
        require(case["state"] == "Review" and text(p, "check") == "Verified")
        require(
            not live or actor not in case.get("authors", []),
            "Independent review required",
        )
        name = specialty(text(p, "specialty"))
        require(
            name in NAMES
            and case.get("specialty", "Unclassified") in ("Unclassified", name),
            "Check original specialty",
        )
        require(not case.get("visit"), "Encounter already independently reviewed")
        case["specialty"] = name
        case["specialty_review"] = dict(
            reviewer=actor,
            ticket=text(p, "ticket"),
            stamp=str(t),
            digest=claim_digest(case),
        )
        return
    if action == "profile_add":
        return add_profile(s, packet(p), actor)
    if action == "episode_add":
        return episode(s, packet(p), actor)
    if action == "profile_accept":
        r = find(s.get("profiles", []), p)
        require(not r.get("reviewer") and text(p, "check") == "Verified")
        require(not live or actor != r["author"], "Independent rule review required")
        r.update(reviewer=actor, ticket=text(p, "ticket"))
        return
    visits = s.setdefault("visits", [])
    if action == "visit_add":
        ep = find(s.get("episodes", []), p)
        data = packet(p)
        ref = text(data, "ref", 100)
        require(ref == data["ref"] and date(data, "service") <= t)
        require(
            not any(
                v["data"]["ref"] == ref and v["state"] != "Returned" for v in visits
            ),
            "Duplicate encounter",
        )
        result = evaluate(s, ep, data)
        visits.append(
            dict(
                id=uid(),
                episode=ep["id"],
                author=actor,
                data=data,
                state="Review",
                **result
            )
        )
        return
    v = find(visits, p)
    require(v["state"] == "Review" and text(p, "check") == "Verified")
    ticket = text(p, "ticket")
    if action == "visit_return":
        v.update(state="Returned", ticket=ticket, reviewer=actor)
        return
    require(action == "visit_accept")
    ep = find(s["episodes"], {"id": v["episode"]})
    require(
        not live or actor not in (v["author"], ep["author"]),
        "Independent encounter review required",
    )
    result = evaluate(s, ep, v["data"])
    require(
        not result["flags"] and all(result[k] == v[k] for k in result),
        "Return encounter for correction or changed rules",
    )
    suite.apply(
        s,
        "audit_batch",
        {"batch": json.dumps(result["priced"])},
        t,
        actor,
        tenant,
        live,
        reviewed=True,
    )
    for x in s["audits"][-len(result["priced"]) :]:
        x.update(visit=v["id"], episode=ep["id"], profile=v["profile"])
    v.update(state="Reviewed", ticket=ticket, reviewer=actor)


def dashboard(s):
    return dict(
        profiles=s.get("profiles", []),
        visits=s.get("visits", []),
        episodes=[
            dict(ep, used_visits=n, used_units=u)
            for ep in s.get("episodes", [])
            for n, u in [usage(s, ep)]
        ],
    )


def current(s, row):
    if not row.get("profile"):
        return True
    cfg = profile(s, row, row["service"])
    return bool(cfg and cfg["id"] == row["profile"])


def claim_digest(r):
    body = [
        r[k] for k in ("id", "specialty", "payer", "reason", "amount", "paid", "proof")
    ]
    return hashlib.sha256(json.dumps(body).encode()).hexdigest()


def hold_unreviewed(s, action, p):
    r = next((x for x in s["items"] if x["id"] == p.get("id")), None)
    if not r or (action == "payer_start" and r["requests"][-1]["kind"] != "appeal"):
        return
    if r.get("visit"):
        v = find(s["visits"], {"id": r["visit"]})
        require(v["state"] == "Reviewed" and v["profile"] == r["profile"])
    else:
        review = r.get("specialty_review")
        require(
            review and review["digest"] == claim_digest(r),
            "Record independent specialty validation in Recover before approval or release",
        )
