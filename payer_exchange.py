"""Bounded plan-to-provider evidence requests in the plan's own Medplum project."""

import datetime as dt, os
from cms_v28 import digest
from common import require
from medplum_client import Client, rid
from medplum_bridge import linked
from payer_origin import signed

SYSTEM = "https://github.com/munisp/medopsglobal/fhir/payer-review"


def permit(packet, tenant, study, actor, t):
    r = signed(packet)
    require(
        r["kind"] == "iq-task-v1"
        and r["tenant"] == tenant
        and r["study"] == study["id"]
    )
    require(
        r["project"] == os.environ["IQ_MEDPLUM_PROJECT"]
        and r["member"] in study["values"]
        and r["director"] == actor
    )
    require(r["source"] == study["scope"]["source"] and r["purpose"] == "documentation")
    start, end = map(dt.date.fromisoformat, (r["issued"], r["expires"]))
    require(start <= t < end <= start + dt.timedelta(days=14))
    for k in ("patient", "provider", "authorization"):
        rid(r[k])
    return r


def client():
    url = os.environ["IQ_MEDPLUM_ORIGIN"].rstrip("/")
    return Client(
        url + "/fhir/R4",
        url + "/oauth2/token",
        os.environ["IQ_MEDPLUM_CLIENT"],
        os.environ["IQ_MEDPLUM_SECRET"],
    )


def exchange(c, r, task_id=None):
    require(c.project() == r["project"])
    require({"read", "create", "search-type"} <= c.capabilities()["Task"])
    patient = c.read("Patient", rid(r["patient"]))
    subject = "Patient/" + r["patient"]
    linked(patient, subject)
    provider = c.read("Organization", rid(r["provider"]))
    require(provider.get("active", True))
    ident = dict(
        system=SYSTEM,
        value=digest(
            [
                r[k]
                for k in (
                    "tenant",
                    "project",
                    "study",
                    "member",
                    "patient",
                    "provider",
                    "purpose",
                )
            ]
        ),
    )
    job = dict(
        resourceType="Task",
        identifier=[ident],
        intent="order",
        status="requested",
        owner=dict(reference="Organization/" + r["provider"]),
        code=dict(text="Review documentation for retrospective payer validation"),
        **{"for": dict(reference=subject)}
    )
    result = c.read("Task", rid(task_id)) if task_id else c.create_once(job, ident)
    linked(result, subject)
    require(
        ident in result["identifier"]
        and result["owner"]["reference"] == job["owner"]["reference"]
        and result["intent"] == job["intent"]
        and result["code"] == job["code"]
    )
    status = result["status"]
    require(
        status
        in (
            "requested",
            "received",
            "accepted",
            "ready",
            "in-progress",
            "on-hold",
            "completed",
            "failed",
            "rejected",
            "cancelled",
            "entered-in-error",
        )
    )
    docs = []
    allowed = r.get("documents", {})
    require(isinstance(allowed, dict) and len(allowed) <= 10)
    if allowed:
        require(
            status == "completed" and task_id and len(result["output"]) == len(allowed)
        )
        seen = set()
        for output in result["output"]:
            ref = output["valueReference"]["reference"]
            kind, doc_id = ref.split("/")
            require(
                kind == "DocumentReference" and doc_id in allowed and doc_id not in seen
            )
            seen.add(doc_id)
            doc = c.read(kind, rid(doc_id))
            linked(doc, subject)
            require(
                doc["content"] and rid(doc["meta"]["versionId"]) == rid(allowed[doc_id])
            )
            require(doc["custodian"]["reference"] == job["owner"]["reference"])
            docs.append(dict(fingerprint=digest(doc), version=allowed[doc_id]))
    return dict(
        documents=docs,
        task=rid(result["id"]),
        status=status,
        version=rid(result["meta"]["versionId"]),
        receipt=digest(result),
    )
