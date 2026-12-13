from domain import steps, apply
import os, json, requests, re


def tasks(s, t):
    import autonomy

    yield from autonomy.recommendations(s, t)
    for v in s.get("visits", []):
        if v["state"] != "Review":
            continue
        disc = v["data"]["discipline"]
        focus = {
            "PT": "Reconcile timed units, authorization and plan certification.",
            "OT": "Review assistant records and shared benefits.",
            "SLP": "Verify treatment documentation and benefit usage.",
            "IRF": "Confirm the stay assessment, grouping and external pricing.",
            "Sports": "Check injury evidence, payer order and equipment records.",
            "Ortho": "Verify the surgical period, laterality, modifiers and implant costs.",
        }
        yield v["id"], disc + " review", dict(
            next=focus[disc], stage="Review", reason="Specialty", revision=v["profile"]
        )
    for r in s["items"]:
        if r["state"] == "Closed":
            continue
        if r.get("team") and r["state"] == "Review":
            import hashlib

            for role, task in {
                "Coding reviewer": "Check procedure, units and coding references against the remittance.",
                "Evidence reviewer": "Review documentation references against the denial reason.",
                "Policy reviewer": "Verify payer policy version and filing window against service date.",
            }.items():
                yield r["id"], role, dict(
                    reason=r["reason"],
                    stage="Review",
                    next=task,
                    revision=hashlib.sha256(r["proof"].encode()).hexdigest(),
                )
        if r.get("follow", {}).get("alert"):
            yield r["id"], "AR escalation", dict(
                reason=r["reason"],
                stage=r["state"],
                next="Review overdue follow-up and record payer response.",
                due=r["follow"]["next"],
            )
        action = {
            "Investigate": steps[r["reason"]],
            "Review": "Verify appeal evidence and actual payer cutoff.",
            "Approved": "Await external filing confirmation.",
            "Filed": "Reconcile the remittance against the open amount.",
        }[r["state"]]
        yield r["id"], "Recovery review", dict(
            reason=r["reason"], stage=r["state"], urgent=r["flag"], next=action
        )


def connections(tenant):
    from urllib.parse import urlsplit

    result = {}
    if tenant and tenant == os.getenv("FHIR_TENANT"):
        for name in (
            "Default",
            "Epic",
            "Oracle",
            "athenahealth",
            "WebPT",
            "Medplum",
            "Other",
        ):
            prefix = "FHIR_" if name == "Default" else "FHIR_" + name.upper() + "_"
            base = os.getenv(prefix + "URL", "")
            parsed = urlsplit(base)
            if (
                parsed.scheme == "https"
                and parsed.hostname
                and not (
                    parsed.username
                    or parsed.password
                    or parsed.query
                    or parsed.fragment
                )
                and os.getenv(prefix + "TOKEN")
            ):
                result[name] = prefix
    return result


def fetch(p, tenant=None):
    prefix = connections(tenant)[p["connection"]] if p.get("connection") else "FHIR_"
    code = p["source"]
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", code):
        raise ValueError("Invalid resource id")
    res = requests.get(
        os.environ[prefix + "URL"].rstrip("/") + "/ExplanationOfBenefit/" + code,
        headers={
            "Authorization": "Bearer " + os.environ[prefix + "TOKEN"],
            "Accept": "application/fhir+json",
        },
        timeout=10,
        allow_redirects=False,
    )
    if res.is_redirect is True:
        raise ValueError("FHIR read failed")
    res.raise_for_status()
    e = res.json()
    if e.get("id") != code or e.get("resourceType") != "ExplanationOfBenefit":
        raise ValueError("Unexpected FHIR resource")
    return {k: e[k] for k in ("id", "status", "resourceType", "insurer")}


def merge(s, p, data, t):
    apply(s, "fhir", dict(p, resource=json.dumps(data)), t)
    s["items"][-1]["ehr"] = p.get("connection", "Default")


def appeal_sections(case, evidence):
    """Ground each section in supplied material. Never send raw evidence to a model."""
    from common import text

    coding = text(evidence, "coding", 500)
    records = text(evidence, "records", 500)
    policy = text(evidence, "policy", 500)
    correction = text(evidence, "correction", 500)
    focus = {
        "Eligibility": "Please reconcile coverage on the date of service with the eligibility record.",
        "Authorization": "Please compare the authorization period and approved units with the billed service.",
        "Documentation": "Please identify any remaining documentation requirement after reviewing the cited records.",
        "Underpayment": "Please itemize the allowed amount, patient responsibility and contractual adjustments.",
    }
    docs = [
        (
            "FHIR evidence",
            f"{d['connection']} DocumentReference/{d['document']} • SHA256 {d['digest']}",
        )
        for d in case.get("documents", [])
    ]
    return docs + [
        (
            "Coding review",
            f"Please review the billed service and associated coding evidence. {coding}",
        ),
        (
            "Supporting documentation",
            f"Please consider the following references in the redetermination. {records}",
        ),
        ("Policy basis", f"{policy}\n{focus[case['reason']]}"),
        ("Requested correction", f"{correction}"),
    ]
