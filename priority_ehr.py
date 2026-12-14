"""Operator-side connection checks. Use stdin for approved fixture references only."""

import base64, hashlib, json, os, re, sys, time, tempfile
from pathlib import Path
from urllib.parse import urlsplit, urljoin
import requests
from common import require
import ehr_auth, ehr_network, transitions

PRIORITY = {
    "Epic": "FHIR R4",
    "Oracle": "FHIR R4",
    "athenahealth": "FHIR R4",
    "WebPT": "HL7 document",
    "Raintree": "Mapped CSV",
    "Prompt": "Mapped CSV",
    "ModMed": "Group export",
}


def readiness(tenant):
    routes = ehr_network.routes(tenant)
    return {
        name: dict(
            path=kind,
            configured=(
                tenant == os.getenv("FHIR_TENANT")
                and bool(tenant)
                and (
                    bool(
                        os.getenv("FHIR_WEBPT_SENDER")
                        and os.getenv("FHIR_WEBPT_FACILITY")
                    )
                    if name == "WebPT"
                    else (
                        bool(os.getenv("FHIR_" + name.upper() + "_MAPPING"))
                        if kind == "Mapped CSV"
                        else name in routes
                        and (
                            name != "ModMed"
                            or os.getenv("FHIR_MODMED_AUTH") == "private_key_jwt"
                        )
                    )
                )
            ),
            verified=False,
        )
        for name, kind in PRIORITY.items()
    }


def document(raw, sender, facility, patient):
    require(len(raw) <= 8000000)
    rows = [s.split("|") for s in raw.strip().split("\r") if s]
    h = rows[0]
    require(
        h[0] == "MSH"
        and h[2:4] == [sender, facility]
        and sender
        and facility
        and h[8].split("^")[0] in ("MDM", "ORU")
        and h[9]
    )
    require(
        [r[3].split("^")[0] for r in rows if r[0] == "PID"] == [patient] and patient
    )
    values = [r[5].split("^") for r in rows if r[0] == "OBX" and r[2] == "ED"]
    require(len(values) == 1)
    _, kind, sub, enc, value = values[0]
    require(
        (kind.lower() in ("application/pdf", "pdf") or sub.lower() == "pdf")
        and enc.lower() == "base64"
    )
    data = base64.b64decode(value, validate=True)
    require(data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF"))
    return dict(
        document_sha256=hashlib.sha256(data).hexdigest(),
        message_sha256=hashlib.sha256(
            json.dumps([sender, facility, h[9]]).encode()
        ).hexdigest(),
        review_required=True,
    )


def same(base, url):
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.netloc == urlsplit(base).netloc
        and not u.fragment
        and not re.search(r"[\\\s]", url)
    )
    return url


def bulk(prefix, group, output):
    require(prefix == "FHIR_MODMED_" and ehr_auth.policy(prefix) == "private_key_jwt")
    require(
        re.fullmatch("[a-zA-Z0-9.-]{1,64}", group)
        and group not in (".", "..")
        and group == os.environ[prefix + "GROUP"]
    )
    base = os.environ[prefix + "URL"].rstrip("/")
    kinds = ["Patient", "Encounter", "Condition"]

    def fetch(url, accept="application/json", extra=None, protected=True):
        headers = {"Accept": accept, **(extra or {})}
        same(base, url)
        if protected:
            headers["Authorization"] = "Bearer " + ehr_auth.token(prefix)
        return requests.get(
            url, headers=headers, timeout=(5, 35), allow_redirects=False, stream=True
        )

    def read(r, limit):
        data = bytearray()
        for b in r.iter_content(65536):
            require(len(data) + len(b) <= limit)
            data.extend(b)
        return data

    with fetch(
        base + "/Group/" + group + "/$export?_type=" + ",".join(kinds),
        "application/fhir+json",
        {"Prefer": "respond-async"},
    ) as r:
        require(r.status_code == 202)
        status = same(base, urljoin(base + "/", r.headers["Content-Location"]))
        delay = int(r.headers.get("Retry-After", 5))
    for _ in range(60):
        require(0 <= delay <= 120)
        time.sleep(max(1, delay))
        with fetch(status) as r:
            if r.status_code == 202:
                delay = int(r.headers.get("Retry-After", 5))
                continue
            require(r.status_code == 200)
            manifest = json.loads(read(r, 2000000))
            break
    else:
        raise ValueError("Export pending")
    require(
        not manifest.get("error")
        and not manifest.get("deleted")
        and not manifest.get("link")
        and type(manifest["requiresAccessToken"]) == bool
        and 0 < len(manifest["output"]) <= 100
    )
    dest = Path(output)
    counts = {k: 0 for k in kinds}
    seen = set()
    remaining = 64000000
    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        path = Path(d) / "bulk.ndjson"
        with path.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            for item in manifest["output"]:
                kind = item["type"]
                require(kind in kinds)
                before = counts[kind]
                with fetch(
                    item["url"],
                    "application/fhir+ndjson",
                    protected=manifest["requiresAccessToken"],
                ) as r:
                    require(r.status_code == 200)
                    raw = read(r, remaining)
                    remaining -= len(raw)
                    for line in raw.splitlines():
                        res = json.loads(line)
                        key = (kind, res["id"])
                        require(
                            res["resourceType"] == kind
                            and re.fullmatch("[A-Za-z0-9.-]{1,64}", key[1])
                            and key not in seen
                        )
                        seen.add(key)
                        counts[kind] += 1
                        f.write(line + b"\n")
                require(
                    item.get("count", counts[kind] - before) == counts[kind] - before
                )
            require(counts["Patient"] > 0)
        os.link(path, dest)
    return dict(counts=counts, review_required=True)


def check(tenant, p):
    require(tenant and tenant == os.environ["FHIR_TENANT"])
    vendor = p["vendor"]
    kind = PRIORITY[vendor]
    if kind == "FHIR R4":
        require("Patient" in p["refs"] and len(p["refs"]) > 1)
        return ehr_network.verify(tenant, vendor, p["patient"], p["refs"])
    if kind == "Group export":
        return bulk(ehr_network.routes(tenant)[vendor], p["group"], p["output"])
    require(p["tenant"] == tenant)
    prefix = "FHIR_" + vendor.upper() + "_"
    if kind == "HL7 document":
        return document(
            p["message"],
            os.environ[prefix + "SENDER"],
            os.environ[prefix + "FACILITY"],
            p["patient"],
        )
    require(
        p["source"] == vendor
        and p["mapping"] == json.loads(os.environ[prefix + "MAPPING"])
    )
    return transitions.compare(p)


if __name__ == "__main__":
    try:
        tenant = os.environ["FHIR_TENANT"]
        if sys.argv[1:] == ["check"]:
            raw = sys.stdin.buffer.read(12000001)
            require(len(raw) <= 12000000)
            print(json.dumps(check(tenant, json.loads(raw))))
        else:
            print(json.dumps(readiness(tenant)))
    except Exception:
        sys.exit(
            "Check incomplete. Review route approval, fixture and transfer configuration."
        )
