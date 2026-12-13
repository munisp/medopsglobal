"""Evidence-first chart review. No raw chart storage or automated coding changes."""

import base64, hashlib, json, re
from collections import Counter
from common import text, require, uid, find, date
import iq_medications, clinical_links, specialist, payer

ACTIONS = {
    "iq_library",
    "iq_publish",
    "iq_chart",
    "iq_fhir",
    "iq_code",
    "iq_validate",
    "iq_sample",
    "iq_audit",
}
MODES = ("Prospective", "Retrospective", "Verification")
AUDITS = ("Mock RADV", "HHS RADV", "Contract RADV", "National RADV")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inline(t, case, p):
    """Only an inline final DocumentReference linked to the original EOB."""
    doc = text(p, "document", 64)
    ev = clinical_links.evidence(t, case["ehr"], case["name"], doc)
    prefix = specialist.connections(t)[case["ehr"]]
    obj = clinical_links.read(prefix, "DocumentReference", doc)
    require(
        digest(json.dumps(obj, sort_keys=True).encode()) == ev["digest"],
        "Chart changed during retrieval",
    )
    require(len(obj["content"]) == 1)
    a = obj["content"][0]["attachment"]
    require(
        a["contentType"].lower().split(";")[0] == "text/plain" and "data" in a,
        "Use the offline chart importer for scanned documents",
    )
    return dict(
        claim=case["name"],
        source=doc,
        body=base64.b64decode(a["data"], validate=True).decode("utf-8"),
        document_hash=ev["digest"],
    )


def library(s):
    return next(
        (r for r in reversed(s.get("libraries", [])) if r.get("reviewer")), None
    )


def extract(raw, lib):
    """Record spans and section names, never persist source text."""
    found = []
    section = "Other"
    for page, body in enumerate(raw.split("\f"), 1):
        section = "Other"
        position = 0
        for line in body.splitlines(keepends=True):
            heading = re.match(
                r"\s*(Assessment|Plan|History|Medications|Diagnoses|Encounter|Problem list)\s*:",
                line,
                re.I,
            )
            if heading:
                section = heading[1].title()
            for entry in lib["terms"]:
                for match in re.finditer(
                    r"(?<!\w)" + re.escape(entry["term"]) + r"(?!\w)", line, re.I
                ):
                    context = line[max(0, match.start() - 72) : match.start()]
                    uncertain = bool(
                        re.search(
                            r"\b(no|not|denies|possible|without|rule out|family history|suspected|negative for)\b[^.;]*$",
                            context,
                            re.I,
                        )
                    )
                    found.append(
                        dict(
                            page=page,
                            offset=position + match.start(),
                            length=len(match[0]),
                            section=section,
                            code=entry["code"],
                            category=entry["kind"],
                            caution=uncertain
                            or section == "History"
                            or entry["kind"] == "Medication",
                        )
                    )
                    require(len(found) <= 150, "Split long charts for review")
            position += len(line)
    return sorted(found, key=lambda x: (x["page"], x["offset"]))


def apply(s, op, p, actor, live, t, tenant=None):
    if op == "iq_library":
        d = json.loads(text(p, "packet", 60000))
        require(
            set(d) == {"version", "source", "terms"}
            and isinstance(d["terms"], list)
            and 0 < len(d["terms"]) <= 250
        )
        libs = s.setdefault("libraries", [])
        version = text(d, "version", 60)
        require(all(r["version"] != version for r in libs), "Version already imported")
        seen = set()
        for term in d["terms"]:
            require(
                set(term) == {"term", "code", "kind"}
                and term["kind"] in ("Diagnosis", "Medication", "Evidence")
            )
            require(re.fullmatch("[A-Z0-9.-]{1,24}", term["code"]))
            term["term"] = text(term, "term", 100)
            key = term["term"].casefold()
            require(key not in seen, "Ambiguous phrase")
            seen.add(key)
        libs.append(
            dict(
                id=uid(),
                version=version,
                source=text(d, "source"),
                terms=d["terms"],
                author=actor,
            )
        )
        return
    if op == "iq_publish":
        row = find(s.get("libraries", []), p)
        require(
            not row.get("reviewer")
            and (not live or actor != row["author"])
            and text(p, "check") == "Verified"
        )
        row.update(reviewer=actor, ticket=text(p, "ticket"))
        return
    charts = s.setdefault("charts", [])
    if op == "iq_sample":
        mode = text(p, "mode")
        n = int(text(p, "count"))
        require(mode in AUDITS and 1 <= n <= 100)
        label = text(p, "ticket")
        pool = [c for c in charts if c["state"] == "Verified" and not c.get("audit")]
        require(n <= len(pool), "Insufficient unaudited verified records")
        seed = digest(json.dumps([label, sorted(c["id"] for c in pool)]).encode())
        for c in sorted(pool, key=lambda x: digest((seed + x["id"]).encode()))[:n]:
            c["audit"] = dict(mode=mode, ticket=label, seed=seed, assigned=actor)
        return
    if op in ("iq_chart", "iq_fhir"):
        case = find(s["items"], p)
        require(case["state"] in ("Investigate", "Review") and not payer.pending(case))
        lib = library(s)
        require(lib, "Publish a reviewed library first")
        data = (
            p["_external"] if op == "iq_fhir" else json.loads(text(p, "packet", 250000))
        )
        require(data["claim"] == case["name"], "Claim mismatch")
        ref = text(data, "source", 100)
        raw = data["body"]
        require(isinstance(raw, str) and raw.strip() and len(raw) <= 180000)
        sha = digest(raw.encode())
        require(
            not any(c["case"] == case["id"] and c["digest"] == sha for c in charts),
            "Duplicate chart",
        )
        mode = text(p, "mode")
        require(mode in MODES and date(p, "service") <= t)
        require(
            text(p, "check") == "Matched", "Confirm identity and service independently"
        )
        chart = dict(
            id=uid(),
            case=case["id"],
            claim=case["name"],
            source=ref,
            service=str(date(p, "service")),
            mode=mode,
            author=actor,
            state="Coding",
            version=lib["version"],
            digest=sha,
            spans=extract(raw, lib),
            origin="FHIR" if op == "iq_fhir" else "Import",
        )
        if "service" in data:
            require(
                data["service"] == chart["service"], "Encounter service date mismatch"
            )
        if "provenance" in data:
            require(re.fullmatch("[0-9a-f]{64}", data["provenance"]))
            chart.update(document_hash=data["provenance"], origin="Encounter import")
        if op == "iq_fhir":
            chart["document_hash"] = data["document_hash"]
        iq_medications.annotate(chart,raw,tenant)
        if tenant and s.get("iq_model"):
            from iq_operations import shadow

            shadow(s, chart, raw, tenant, t)
        charts.append(chart)
        reset(case, actor)
        return
    c = find(charts, p)
    case = find(s["items"], dict(id=c["case"]))
    ticket = text(p, "ticket")
    if op == "iq_audit":
        a = c["audit"]
        require(
            not a.get("result")
            and c["state"] == "Verified"
            and p["result"] in ("Supported", "Discrepancy")
        )
        require(
            not live or actor not in (c["author"], c["coder"], c["reviewer"]),
            "Independent auditor required",
        )
        a.update(result=p["result"], reviewer=actor, reference=ticket)
        if p["result"] == "Discrepancy":
            c["state"] = "Correction"
            if case["state"] in (
                "Investigate",
                "Review",
                "Approved",
            ) and not payer.pending(case):
                reset(case, actor)
        return
    require(
        case["state"] in ("Investigate", "Review") and not payer.pending(case),
        "Resolve external case status first",
    )
    if op == "iq_code":
        require(c["state"] in ("Coding", "Correction"))
        decisions = json.loads(text(p, "packet", 35000))
        require(
            isinstance(decisions, list) and len(decisions) == len(c["spans"]),
            "One decision per span, in order",
        )
        for decision, span in zip(decisions, c["spans"]):
            require(decision in ("Supported", "Unsupported", "Query", "Context"))
            if span["category"] == "Medication" or span["caution"]:
                require(
                    decision != "Supported",
                    "Context-only span. Obtain affirmative documentation.",
                )
        disposition = text(p, "disposition")
        require(
            disposition in ("No change", "Review addition", "Review removal", "Query")
        )
        require(
            disposition != "Review addition"
            or any(
                x == "Supported" and y["category"] == "Diagnosis"
                for x, y in zip(decisions, c["spans"])
            )
        )
        if c["state"] == "Correction":
            c.setdefault("history", []).append(
                {
                    k: c.pop(k)
                    for k in (
                        "coder",
                        "decisions",
                        "disposition",
                        "ticket",
                        "reviewer",
                        "reference",
                        "audit",
                    )
                    if k in c
                }
            )
        c.update(
            coder=actor,
            decisions=decisions,
            disposition=disposition,
            ticket=ticket,
            state="Verification",
        )
    elif op == "iq_validate":
        require(c["state"] == "Verification" and p["result"] in ("Verify", "Return"))
        require(
            not live or actor not in (c["author"], c["coder"]),
            "Independent chart reviewer required",
        )
        if p["result"] == "Verify":
            require(
                c["disposition"] != "Query" and "Query" not in c["decisions"],
                "Return unresolved queries",
            )
        c.update(
            reviewer=actor,
            reference=ticket,
            state="Verified" if p["result"] == "Verify" else "Correction",
        )
    else:
        raise ValueError("Unknown chart action")
    reset(case, actor)


def reset(case, actor):
    case.update(state="Investigate")
    for key in ("team", "proof", "specialty_review"):
        case.pop(key, None)
    if actor not in case.setdefault("authors", []):
        case["authors"].append(actor)


def guard(s, cid):
    require(
        all(
            c["state"] == "Verified"
            and (not c.get("audit") or c["audit"].get("result") == "Supported")
            for c in s.get("charts", [])
            if c["case"] == cid
        ),
        "Resolve chart review or audit before release",
    )


def summary(s):
    charts = s.get("charts", [])
    verified = [
        x
        for x in charts
        if x["state"] == "Verified"
        and (not x.get("audit") or x["audit"].get("result") == "Supported")
    ]
    stats = Counter()
    for x in verified:
        for span, outcome in zip(x["spans"], x["decisions"]):
            stats[(x["version"], span["code"], outcome)] += 1
    ranked = []
    for chart in charts:
        uncertainty = 0
        for span in chart["spans"]:
            k = chart["version"], span["code"]
            yes = stats[(*k, "Supported")]
            no = stats[(*k, "Unsupported")]
            uncertainty += 1 - abs(yes - no) / (yes + no + 2)
        ranked.append(dict(chart, uncertainty=round(uncertainty, 2)))
    return dict(
        charts=sorted(ranked, key=lambda x: x["uncertainty"]),
        libraries=s.get("libraries", []),
        feedback=[
            dict(version=k[0], code=k[1], outcome=k[2], count=v)
            for k, v in sorted(stats.items())
        ],
    )
