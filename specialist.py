from domain import steps, apply
import os, json, requests, re


def tasks(s, t):
    for r in s["items"]:
        if r["state"] == "Closed":
            continue
        action = {
            "Investigate": steps[r["reason"]],
            "Review": "Verify appeal evidence and actual payer cutoff.",
            "Approved": "Await external filing confirmation.",
            "Filed": "Reconcile the remittance against the open amount.",
        }[r["state"]]
        yield r["id"], "Recovery review", dict(
            reason=r["reason"], stage=r["state"], urgent=r["flag"], next=action
        )


def fetch(p):
    code = p["source"]
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", code):
        raise ValueError("Invalid resource id")
    res = requests.get(
        os.environ["FHIR_URL"].rstrip("/") + "/ExplanationOfBenefit/" + code,
        headers={
            "Authorization": "Bearer " + os.environ["FHIR_TOKEN"],
            "Accept": "application/fhir+json",
        },
        timeout=10,
        allow_redirects=False,
    )
    res.raise_for_status()
    e = res.json()
    if e.get("id") != code or e.get("resourceType") != "ExplanationOfBenefit":
        raise ValueError("Unexpected FHIR resource")
    return {k: e[k] for k in ("id", "status", "resourceType", "insurer")}


def merge(s, p, data, t):
    apply(s, "fhir", dict(p, resource=json.dumps(data)), t)
