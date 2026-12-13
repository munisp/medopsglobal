"""Read-only Stedi route verification. Never print provider or account records."""

import json
import os
import re
import requests
from coding import npi
from x12 import check

FIELDS = {
    "270": "eligibilityCheck",
    "276": "claimStatus",
    "837P": "professionalClaimSubmission",
    "837I": "institutionalClaimSubmission",
    "837D": "dentalClaimSubmission",
    "835": "claimPayment",
}
DIRECTORY = "https://payers.us.stedi.com/2024-04-01/payer/"
ENROLLMENTS = "https://enrollments.us.stedi.com/2024-09-01/enrollments/"


def get(url):
    key = os.environ["EDI_KEY"].strip()
    check(key)
    with requests.get(
        url,
        headers={"Authorization": key},
        timeout=(4, 10),
        allow_redirects=False,
        stream=True,
    ) as r:
        check(r.status_code == 200)
        raw = bytearray()
        for part in r.iter_content(65536):
            raw.extend(part)
            check(len(raw) <= 2000000)
        return json.loads(raw)


def configuration():
    e = os.environ
    check(
        e["EDI_PROVIDER"] == "stedi"
        and re.fullmatch("[A-Z0-9]{4,12}", e["EDI_STEDI_ID"])
    )
    check(npi(e["EDI_BILLING_NPI"]) and e["EDI_PAYER"].strip())
    refs = json.loads(e.get("EDI_ENROLLMENT_IDS", "{}"))
    check(
        isinstance(refs, dict)
        and all(
            k in FIELDS and re.fullmatch("[A-Za-z0-9_-]{1,100}", v)
            for k, v in refs.items()
        )
    )
    check(set(e["EDI_GUIDES"].split(",")) <= FIELDS.keys())
    return refs


def verify(kind=None, body=None):
    refs = configuration()
    e = os.environ
    sid = e["EDI_STEDI_ID"]
    payer = e["EDI_PAYER"]
    provider = e["EDI_BILLING_NPI"]
    if kind:
        check(kind in e["EDI_GUIDES"].split(","))
        role = "85" if kind.startswith("837") else "1P"
        ids = [r[9] for r in body if r[:2] == ["NM1", role] and r[8:9] == ["XX"]]
        check(
            ids and set(ids) == {provider}, "Unexpected billing or requesting provider"
        )
    record = get(DIRECTORY + sid)["payer"]
    check(
        record["stediId"] == sid
        and payer in [record["primaryPayerId"], *record.get("aliases", [])]
    )
    verified = {}
    cache = {}
    for k in ([kind] if kind else sorted(set(e["EDI_GUIDES"].split(",")) | {"835"})):
        field = FIELDS[k]
        status = record["transactionSupport"][field]
        if status == "SUPPORTED" and k not in refs:
            verified[k] = "SUPPORTED"
            continue
        check(
            status in ("ENROLLMENT_REQUIRED", "SUPPORTED") and k in refs,
            "Enrollment evidence required",
        )
        ref = refs[k]
        if ref not in cache:
            cache[ref] = get(ENROLLMENTS + ref)
        data = cache[ref]
        check(
            data["id"] == ref
            and data["status"] == "LIVE"
            and data["provider"]["npi"] == provider
            and data["payer"]["stediPayerId"] == sid
            and data["payer"].get("submittedPayerIdOrAlias", record["primaryPayerId"])
            == payer
            and data["transactions"][field]["enroll"] is True,
            "Provider enrollment mismatch",
        )
        verified[k] = "LIVE"
    return verified


def check_route():
    if os.getenv("EDI_PROVIDER") == "stedi":
        return verify()


if __name__ == "__main__":
    try:
        print(json.dumps({"route": verify(), "submitted": False}))
    except Exception:
        print(json.dumps({"route": "BLOCKED", "submitted": False}))
        raise SystemExit(2)
