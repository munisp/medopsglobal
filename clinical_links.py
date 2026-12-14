"""FHIR evidence provenance and constrained X217 response interpretation."""

import ehr_auth
import os, hashlib, json, re, datetime as dt
import requests
from common import require, find, text
import specialist, x12, payer


def read(prefix, resource, identifier=None):
    path = resource
    if identifier is not None:
        require(
            re.fullmatch(r"[A-Za-z0-9.-]{1,64}", identifier)
            and identifier not in (".", "..")
        )
        path += "/" + identifier
    with requests.get(
        os.environ[prefix + "URL"].rstrip("/") + "/" + path,
        headers={
            "Authorization": "Bearer " + ehr_auth.token(prefix),
            "Accept": "application/fhir+json",
        },
        allow_redirects=False,
        timeout=(4, 10),
        stream=True,
    ) as response:
        require(response.status_code == 200, "FHIR read unavailable")
        buf = bytearray()
        for part in response.iter_content(32768):
            buf.extend(part)
            require(len(buf) <= 2000000)
        obj = json.loads(buf)
    if identifier is not None:
        require(obj["resourceType"] == resource and obj["id"] == identifier)
    return obj


def capability(prefix):
    data = read(prefix, "metadata")
    require(
        data["resourceType"] == "CapabilityStatement"
        and data["status"] == "active"
        and data["fhirVersion"].startswith("4.0."),
        "Expected an active FHIR R4 endpoint",
    )
    types = {
        r["type"]
        for rest in data["rest"]
        if rest["mode"] == "server"
        for r in rest["resource"]
        if any(i["code"] == "read" for i in r.get("interaction", []))
    }
    require(
        {"ExplanationOfBenefit", "DocumentReference"} <= types,
        "EOB and document reads required",
    )
    return data["fhirVersion"]


def evidence(tenant, connection, claim, doc):
    prefix = specialist.connections(tenant)[connection]
    version = capability(prefix)
    eob = read(prefix, "ExplanationOfBenefit", claim)
    obj = read(prefix, "DocumentReference", doc)
    patient = eob["patient"]["reference"]
    require(
        eob["status"] == "active"
        and re.fullmatch(r"Patient/[A-Za-z0-9.-]{1,64}", patient)
        and obj["subject"]["reference"] == patient,
        "Patient or claim mismatch",
    )
    require(
        obj["status"] == "current"
        and obj["docStatus"] in ("final", "amended")
        and obj.get("content"),
        "Document unavailable or not finalized",
    )
    return dict(
        connection=connection,
        eob=claim,
        document=doc,
        version=version,
        digest=hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest(),
    )


def attach(s, p, actor):
    r = find(s["items"], p)
    ev = p["_external"]
    require(r["state"] in ("Investigate", "Review") and not payer.pending(r))
    require(
        r["name"] == ev["eob"] and r.get("ehr") == ev["connection"],
        "Use original EOB connection",
    )
    docs = r.setdefault("documents", [])
    require(
        len(docs) < 5 and not any(d["document"] == ev["document"] for d in docs),
        "Duplicate or excess evidence",
    )
    docs.append(dict(ev, actor=actor))
    if actor not in r.setdefault("authors", []):
        r["authors"].append(actor)
    r.update(state="Investigate")
    r.pop("proof", None)
    r.pop("team", None)


def detail(raw, direction):
    _, tx, separator = x12.parse(raw)
    require(len(tx) == 1 and tx[0][0] == "278")
    rows = tx[0][1]

    def one(tag, pred=lambda r: True):
        hits = [r for r in rows if r[0] == tag and pred(r)]
        require(len(hits) == 1, "Review ambiguous 278 " + tag)
        return hits[0]

    require(one("BHT")[1:3] == ["0007", "13" if direction == "out" else "11"])
    require(
        not any(r[0] in ("AAA", "SV2", "SV3") for r in rows),
        "Review exception or unsupported 278 service",
    )
    service = one("SV1")
    codes = service[1].split(separator)
    require(codes[0] == "HC" and service[3] == "UN" and service[4].isdigit())
    trace = one("TRN", lambda r: r[1] == ("1" if direction == "out" else "2"))[2]
    member = one("NM1", lambda r: r[1] == "IL")[9]
    plan = one("NM1", lambda r: r[1] == "X3")[9]
    require(member.strip() and trace.strip() and plan == os.environ["EDI_PAYER"])
    date = one("DTP", lambda r: r[1] in ("472", "AAH"))
    require(date[2] == "D8")
    service_date = str(dt.datetime.strptime(date[3], "%Y%m%d").date())
    return (trace, member, plan, codes, service[4], service_date), (
        one("HCR") if direction == "in" else None
    )


def import_decision(q, tenant, s, p, actor, live):
    import exchange, edi_release

    r = find(s.get("screens", []), p)
    require(
        not payer.pending(r)
        and not r.get("outcome")
        and not r.get("proposed")
        and r["decision"] in ("Unverified", "Awaiting decision", "Request rejected"),
        "Resolve current request first",
    )
    require(
        tenant == os.getenv("EDI_TENANT") and os.getenv("EDI_PROVIDER") == "partner"
    )
    if live:
        require(os.getenv("EDI_USAGE") == "P")
        edi_release.verify(exchange.route())

    def fetch(field, states):
        row = q(
            "SELECT payload,state,route FROM edi_files WHERE tenant=? AND id=? AND kind='278'",
            (tenant, text(p, field)),
        ).fetchone()
        require(
            row and row[1] in states and row[2] == exchange.route(),
            "Verify 278 file and route",
        )
        return exchange.read(row[0])

    req, _ = detail(fetch("outbound", ("receipt", "confirmed")), "out")
    resp, hcr = detail(fetch("inbound", ("received",)), "in")
    require(
        req == resp
        and (req[0], req[2], req[3][1], int(req[4]), req[5])
        == (r["name"], r["payer"], r["procedure"], r["units"], r["service"]),
        "278 does not match service",
    )
    require(
        hcr[1] in ("A1", "A3") and len(hcr) > 2 and hcr[2].strip(),
        "Review partial, pending or incomplete decision",
    )
    require(
        q(
            "UPDATE edi_files SET state='imported' WHERE tenant=? AND id=? AND state='received'",
            (tenant, p["inbound"]),
        ).rowcount
        == 1
    )
    exchange.log(q, tenant, p["inbound"], actor, "278_review")
    approved = hcr[1] == "A1"
    r.update(
        decision="Review",
        proposed=dict(
            decision="Approved" if approved else "Denied",
            reference=hcr[2],
            valid_from=r["service"],
            valid_until=r["service"],
            approved_units=r["units"] if approved else 0,
            actor=actor,
            inbound=p["inbound"],
            outbound=p["outbound"],
        ),
    )
