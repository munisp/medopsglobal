"""Cross-product evidence review. Never write back to payer or clinical data."""

import base64, json, os, re, datetime as dt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from common import require, text, find, uid
from cms_v28 import ARCHIVE, SEGMENTS, digest

ACTIONS = {"iq_link", "iq_decide", "iq_scores", "iq_reconcile", "iq_release"}
PRODUCTS = {
    "Revenue": ["payer_acceptance", "clearinghouse", "deposit_reconciliation"],
    "Integrity": ["terminology", "nlp_validation", "audit_validation"],
    "Risk": ["terminology", "nlp_validation", "cms_parity", "benchmark_rights"],
    "Quality": ["measure_rights", "measure_certification", "benchmark_rights"],
}
SHARED = [
    "privacy",
    "security",
    "infrastructure",
    "customer_acceptance",
    "vendor_access",
]


def signed(packet):
    try:
        raw = base64.b64decode(packet["payload"], validate=True)
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(os.environ["MEDOPS_IQ_AUTHORITY"], validate=True)
        )
        key.verify(base64.b64decode(packet["signature"], validate=True), raw)
        return json.loads(raw)
    except Exception:
        raise ValueError("Invalid IQ signature") from None


def verify(packet, tenant, t):
    try:
        r = signed(packet)
        product = r["product"]
        if product != "Revenue" and (
            os.getenv("MODE") == "deployed" or "qualification" in r
        ):
            from iq_qualification import validate

            validate(product, r["qualification"])
        start, end = map(dt.date.fromisoformat, (r["issued"], r["expires"]))
        require(start <= t < end <= start + dt.timedelta(days=90))
        require(
            r["tenant"] == tenant
            and r["image"] == os.environ["IMAGE"]
            and re.search("@sha256:[0-9a-f]{64}$", r["image"])
        )
        require(
            r["approved"] is True
            and text(r, "scope")
            and set(r["evidence"]) == set(SHARED + PRODUCTS[product])
        )
        require(
            len(set(r["evidence"].values())) == len(r["evidence"])
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in r["evidence"].values())
        )
        return r
    except Exception:
        raise ValueError(
            "Check signed product evidence, deployment and dates"
        ) from None


def stamp(c):
    return digest({k: v for k, v in c.items() if k != "audit"})


def active(c):
    return c["state"] == "Verified" and (
        "audit" not in c or c["audit"].get("result") == "Supported"
    )


def apply(s, op, p, actor, live, t, tenant):
    if op == "iq_release":
        packet = json.loads(text(p, "packet", 25000))
        r = verify(packet, tenant, t)
        records = s.setdefault("product_evidence", {})
        old = records.get(r["product"])
        require(
            not old
            or dt.date.fromisoformat(r["issued"]) > dt.date.fromisoformat(old["issued"])
        )
        records[r["product"]] = dict(packet=packet, issued=r["issued"], actor=actor)
        return
    links = s.setdefault("iq_links", [])
    ticket = text(p, "ticket")
    if op == "iq_decide":
        link = find(links, p)
        if link["product"] == "Risk" and p["decision"] != "Return":
            import pop_review

            pop_review.check(
                s, find(s["populations"], dict(id=link["plan"])), tenant, t, live
            )
        c = find(s["charts"], dict(id=link["chart"]))
        require(
            "decision" not in link and p["decision"] in ("Accept evidence", "Return")
        )
        require(
            not live
            or actor
            not in (link["actor"], c["author"], c.get("coder"), c.get("reviewer")),
            "Independent evidence reviewer required",
        )
        if live and p["decision"] != "Return":
            for product in ("Integrity", link["product"]):
                evidence = s.get("product_evidence", {}).get(product)
                require(evidence, "Current " + product + " evidence required")
                approval = verify(evidence["packet"], tenant, t)
                require(approval["product"] == product)
                if "qualification" in approval:
                    if product == "Quality":
                        plan = find(s["populations"], dict(id=link["plan"]))
                        require(
                            approval["qualification"]["versions"]
                            == digest(plan["versions"]),
                            "Measure version has changed",
                        )
                    elif product == "Integrity":
                        lib = next(
                            (x for x in s["libraries"] if x["version"] == c["version"]),
                            None,
                        )
                        require(
                            lib
                            and digest(
                                {k: lib[k] for k in ("source", "terms", "version")}
                            )
                            == approval["qualification"]["library"],
                            "Review library has changed",
                        )
        if p["decision"] != "Return":
            require(
                active(c) and stamp(c) == link["stamp"],
                "Changed evidence must be returned",
            )
        link.update(
            decision=p["decision"],
            reviewer=actor,
            reference=ticket,
            reviewed=str(t),
            regulated=live,
        )
        return
    plan = find(s.get("populations", []), p)
    require(plan.get("reviewer"))
    if op == "iq_scores":
        require(
            not plan.get("signoffs", {}).get("Risk"), "Reopen Risk before rescoring"
        )
        stage_scores(plan, p, actor, live, t, tenant, ticket)
        return
    if op == "iq_reconcile":
        run = plan["runs"][-1]
        require(not run.get("decision") and p["decision"] in ("Reconciled", "Return"))
        require(not live or actor != run["actor"])
        require(text(p, "check") == run["digest"], "Compare the original output digest")
        if live and p["decision"] == "Reconciled":
            evidence = s.get("product_evidence", {}).get("Risk")
            require(
                evidence and verify(evidence["packet"], tenant, t)["product"] == "Risk",
                "Current Risk evidence required",
            )
        run.update(
            decision=p["decision"],
            reviewer=actor,
            reference=ticket,
            reviewed=str(t),
            regulated=live,
        )
        return
    require(op == "iq_link" and p["check"] == "Matched")
    c = find(s.get("charts", []), dict(id=text(p, "chart")))
    require(
        active(c) and c["service"][:4] == plan.get("service_year", plan["period"]),
        "Use a verified chart for the service year",
    )
    m = next((m for m in plan["members"] if m["key"] == text(p, "member")), None)
    require(m)
    area, target = text(p, "product"), text(p, "target")
    require(
        (area == "Quality" and m["measures"].get(target) == "Gap")
        or (area == "Risk" and target in m["prior"] and target not in m["current"])
        or (
            area == "Risk"
            and any(
                q["member"] == m["key"] and q["target"] == target
                for q in plan.get("pi", {}).get("result", {}).get("queue", [])
            )
        ),
        "Select an open item",
    )
    if area == "Risk" and plan.get("pi"):
        import pop_review

        pop_review.check(s, plan, tenant, t, live)
    i = int(text(p, "span")) - 1
    require(
        0 <= i < len(c["spans"])
        and c["decisions"][i] == "Supported"
        and (area == "Quality" or c["spans"][i]["category"] == "Diagnosis"),
        "Use a supported span",
    )
    for x in links:
        if x.get("decision") == "Return":
            continue
        if x["chart"] == c["id"]:
            require(
                x["plan"] == plan["id"] and x["member"] == m["key"],
                "Check existing chart identity binding",
            )
            require(
                (x["product"], x["target"], x["stamp"]) != (area, target, stamp(c)),
                "Already linked",
            )
    links.append(
        dict(
            id=uid(),
            member=m["key"],
            plan=plan["id"],
            label=plan["plan"],
            period=plan["period"],
            service=c["service"],
            product=area,
            target=target,
            chart=c["id"],
            claim=c["claim"],
            stamp=stamp(c),
            source=c["digest"],
            span=i + 1,
            evidence=c["spans"][i],
            actor=actor,
            ticket=ticket,
            day=str(t),
        )
    )


def dashboard(s, tenant, t, cert):
    cards = []
    for name, needs in PRODUCTS.items():
        record = s.get("product_evidence", {}).get(name)
        try:
            r = verify(record["packet"], tenant, t) if record else None
        except ValueError:
            r = None
        blocked = [] if r else SHARED + needs
        if name == "Revenue" and cert["issue"]:
            blocked = blocked + ["current_payer_verification"]
        cards.append(
            dict(
                name=name,
                blocked=blocked,
                scope=r["scope"] if r else "",
                expires=r["expires"] if r else None,
            )
        )
    charts = {c["id"]: c for c in s.get("charts", [])}
    held = set()
    for plan in s.get("populations", []):
        if plan.get("pi", {}).get("envelope"):
            import pop_review

            try:
                pop_review.check(s, plan, tenant, t, True)
            except ValueError:
                held.add(plan["id"])
    links = []
    for x in s.get("iq_links", []):
        c = charts[x["chart"]]
        state = x.get("decision", "Pending")
        if state != "Return" and (not active(c) or stamp(c) != x["stamp"]):
            state = "Held"
        if (
            state == "Accept evidence"
            and x.get("regulated")
            and any(
                card["blocked"]
                for card in cards
                if card["name"] in ("Integrity", x["product"])
            )
        ):
            state = "Held"
        if x["plan"] in held and x["product"] == "Risk" and state == "Accept evidence":
            state = "Held"
        links.append(dict(x, state=state))
    return dict(cards=cards, links=links)


def stage_scores(plan, p, actor, live, t, tenant, ticket):
    require(plan["period"] == "2026" and plan["segment"] == "Medicare Advantage")
    require(not plan.get("runs") or plan["runs"][-1].get("decision") == "Return")
    data = json.loads(text(p, "packet", 600000))
    if live:
        attestation = signed(data.pop("attestation"))
        require(
            attestation
            == dict(tenant=tenant, kind="CMS-HCC-2026-T", digest=digest(data)),
            "Wrong scoring attestation",
        )
    require(
        set(data) == {"cohort", "archive", "inputs", "results"}
        and data["archive"] == ARCHIVE
        and data["cohort"] == plan["fingerprint"]
        and re.fullmatch("[a-f0-9]{64}", data["inputs"]),
        "Check model release and original plan digest",
    )
    require(set(data["results"]) == {m["key"] for m in plan["members"]})
    diffs = []
    for m in plan["members"]:
        row = data["results"][m["key"]]
        require(
            set(row) == {"segment", "scores", "hcc"}
            and isinstance(row["scores"], dict)
            and set(row["scores"]) == set(SEGMENTS)
            and row["segment"] in SEGMENTS
        )
        require(
            all(type(n) is int and 0 <= n <= 1000000 for n in row["scores"].values())
        )
        require(
            isinstance(row["hcc"], list)
            and all(re.fullmatch("HCC[0-9]{1,3}", v) for v in row["hcc"])
        )
        score = row["scores"][row["segment"]]
        diffs.append(
            dict(
                member=m["key"], delta=score - m["raf"]["V28"], calculated=score, **row
            )
        )
    plan.setdefault("runs", []).append(
        dict(
            results=diffs,
            inputs=data["inputs"],
            digest=digest(data),
            actor=actor,
            ticket=ticket,
            day=str(t),
        )
    )
