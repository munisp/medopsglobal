"""Tenant-approved endpoints only. A route is never a vendor certification."""

import ehr_auth
import os, re, json, requests
from urllib.parse import urlsplit
from common import require
from cms_v28 import digest

# Configuration aliases for customer-approved gateways. No implied vendor support.
GROUPS = {
    "Enterprise and ambulatory": [
        "Epic",
        "Oracle",
        "athenahealth",
        "eClinicalWorks",
        "NextGen",
        "Veradigm",
        "MEDITECH",
        "Greenway",
        "DrChrono",
        "AdvancedMD",
        "Practice Fusion",
        "Elation",
        "OpenEMR",
        "Altera",
        "Office Ally",
        "Tebra",
        "CareCloud",
        "Qualifacts",
        "EHR Your Way",
    ],
    "Rehabilitation": [
        "WebPT",
        "Raintree",
        "Prompt",
        "Clinicient",
        "TheraOffice",
        "Therabill",
        "HENO",
        "Fusion",
        "Jane",
        "PTEverywhere",
        "Practice Perfect",
        "Net Health",
        "TheraPlatform",
        "SimplePractice",
        "TheraNest",
        "Netsmart",
        "WellSky",
        "RXNT",
        "Ensora Health",
    ],
    "Orthopedics and sports": [
        "ModMed",
        "Exscribe",
        "SRS Health",
        "athletic trainer system",
        "Healthy Roster",
        "SportsWare",
        "InjureFree",
    ],
    "Intermediaries": ["Default", "Medplum", "Other"],
}
READS = (
    "Patient",
    "Appointment",
    "Encounter",
    "Coverage",
    "ExplanationOfBenefit",
    "DocumentReference",
    "ClaimResponse",
    "Observation",
    "Condition",
    "Task",
)


def aliases():
    result = {name: group for group, names in GROUPS.items() for name in names}
    for name in filter(None, os.getenv("FHIR_CUSTOM_ROUTES", "").split(",")):
        require(re.fullmatch("[A-Za-z][A-Za-z0-9]{1,40}", name))
        result[name] = "Customer gateway"
    return result


def routes(tenant):
    if not tenant or tenant != os.getenv("FHIR_TENANT"):
        return {}
    found = {}
    used = set()
    for name in aliases():
        key = (
            "FHIR_"
            if name == "Default"
            else "FHIR_" + re.sub("[^A-Z0-9]", "", name.upper()) + "_"
        )
        require(key not in used, "Duplicate FHIR prefix")
        used.add(key)
        url = os.getenv(key + "URL", "")
        u = urlsplit(url)
        if (
            u.scheme == "https"
            and u.hostname
            and not (u.username or u.password or u.fragment or u.query)
            and ehr_auth.configured(key)
        ):
            found[name] = key
    return found


def request(tenant, route, path):
    prefix = routes(tenant)[route]
    url = os.environ[prefix + "URL"].rstrip("/") + "/" + path
    with requests.get(
        url,
        headers={
            "Accept": "application/fhir+json",
            "Authorization": "Bearer " + ehr_auth.token(prefix),
        },
        allow_redirects=False,
        timeout=(4, 12),
        stream=True,
    ) as r:
        require(r.status_code == 200, "FHIR route did not respond successfully")
        data = bytearray()
        for chunk in r.iter_content(65536):
            require(len(data) + len(chunk) <= 2000000, "FHIR page too large")
            data.extend(chunk)
        return json.loads(data)


def discover(tenant, route):
    doc = request(tenant, route, "metadata")
    require(
        doc["resourceType"] == "CapabilityStatement"
        and doc["status"] == "active"
        and doc["fhirVersion"].startswith("4.0.")
    )
    reads = set()
    for rest in doc["rest"]:
        if rest.get("mode") != "server":
            continue
        for res in rest.get("resource", []):
            if res["type"] in READS and any(
                i["code"] == "read" for i in res.get("interaction", [])
            ):
                reads.add(res["type"])
    required = {
        "Claim evidence": ["ExplanationOfBenefit", "DocumentReference"],
        "Visit intake": ["Appointment", "Patient", "Coverage"],
        "Chart evidence": ["Encounter", "Condition", "Observation"],
    }
    return dict(
        route=route,
        version=doc["fhirVersion"],
        advertised=sorted(reads),
        missing={k: sorted(set(v) - reads) for k, v in required.items()},
        metadata=digest(doc),
        validated=False,
    )


def verify(tenant, route, patient, refs):
    """Confirm record linkage on an authorized fixture without returning patient data."""
    require(
        type(refs) == dict and 0 < len(refs) <= len(READS) and set(refs) <= set(READS)
    )
    info = discover(tenant, route)
    require(set(refs) <= set(info["advertised"]))
    for key in [patient, *refs.values()]:
        require(re.fullmatch(r"[A-Za-z0-9.-]{1,64}", key) and key not in (".", ".."))
    target = "Patient/" + patient
    for kind, key in refs.items():
        r = request(tenant, route, kind + "/" + key)
        require(r["resourceType"] == kind and r["id"] == key)
        if kind == "Patient":
            require(key == patient)
        elif kind == "Appointment":
            require(
                [
                    p["actor"]["reference"]
                    for p in r["participant"]
                    if p.get("actor", {}).get("reference", "").startswith("Patient/")
                ]
                == [target]
            )
        else:
            field = {
                "Coverage": "beneficiary",
                "ExplanationOfBenefit": "patient",
                "ClaimResponse": "patient",
                "Task": "for",
            }.get(kind, "subject")
            require(r[field]["reference"] == target, "Cross-patient record held")
    return dict(info, verified_reads=sorted(refs))


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tenant")
    parser.add_argument("alias")
    parser.add_argument("--fixture", type=Path)
    args = parser.parse_args()
    try:
        if args.fixture:
            p = json.loads(args.fixture.read_bytes())
            out = verify(args.tenant, args.alias, p["patient"], p["refs"])
        else:
            out = discover(args.tenant, args.alias)
        print(json.dumps(out))
    except Exception:
        raise SystemExit(
            "Route held. Check tenant, server capability, scope and fixture linkage."
        )
