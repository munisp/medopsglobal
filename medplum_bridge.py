"""One patient-bound FHIR graph per approved exchange. Medplum owns target IDs."""

import uuid
from urllib.parse import urlencode
from common import require
from cms_v28 import digest
from medplum_client import rid

SYSTEM = "https://github.com/munisp/medopsglobal/fhir/source"
STAMP = SYSTEM + "/snapshot"
FIELDS = {
    "Coverage": "beneficiary",
    "ExplanationOfBenefit": "patient",
    "Claim": "patient",
    "Task": "for",
    **{
        k: "subject"
        for k in (
            "DocumentReference",
            "Condition",
            "Observation",
            "Procedure",
            "DiagnosticReport",
            "MedicationRequest",
            "Encounter",
            "ServiceRequest",
        )
    },
}
SUPPORTED = {"Patient", "Appointment", *FIELDS}
PURPOSES = {
    "documentation": "Review missing documentation",
    "reconcile": "Review remittance discrepancy",
    "authorization": "Review authorization evidence",
}


def address(r):
    return r["resourceType"] + "/" + rid(r["id"])


def linked(r, patient):
    kind = r["resourceType"]
    require(kind in SUPPORTED and not r.get("contained"))
    if kind == "Patient":
        require(address(r) == patient and r.get("active", True) and not r.get("link"))
    elif kind == "Appointment":
        people = [
            v["actor"]["reference"]
            for v in r["participant"]
            if v.get("actor", {}).get("reference", "").startswith("Patient/")
        ]
        require(people == [patient])
    else:
        require(r[FIELDS[kind]]["reference"] == patient)
    if kind == "ExplanationOfBenefit":
        require(r["status"] == "active")
    if kind == "DocumentReference":
        require(r["status"] == "current" and r.get("docStatus") in ("final", "amended"))
        require(all("data" not in c["attachment"] for c in r["content"]))
    require(
        not any(t.get("code") == "SUBSETTED" for t in r.get("meta", {}).get("tag", []))
    )


def remap(value, refs, namespace):
    if isinstance(value, list):
        return [remap(v, refs, namespace) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        if k in (
            "data",
            "photo",
            "valueAttachment",
            "presentedForm",
            "contentAttachment",
            "contentBase64Binary",
        ):
            raise ValueError("Embedded media not supported")
        if k == "reference":
            require(isinstance(v, str))
            if v in refs:
                out[k] = refs[v]
            else:
                require(not v.startswith(("Patient/", "#")) and "/Patient/" not in v)
                out["identifier"] = dict(
                    system=SYSTEM + "/unselected", value=digest([namespace, v])
                )
        elif k == "attachment" and isinstance(v, dict):
            # Do not copy attachments or expiring download links.
            require("data" not in v)
            out[k] = {
                field: v[field]
                for field in ("contentType", "size", "hash", "creation")
                if field in v
            }
            require(out[k])
        elif k != "text" or not isinstance(v, dict) or "div" not in v:
            out[k] = remap(v, refs, namespace)
    return out


class Bridge:
    def __init__(self, source, target, namespace, project, source_project=None):
        self.source_project = source_project
        self.source = source
        self.target = target
        self.namespace = namespace
        self.project = project
        require(source.base != target.base)

    def check(self, kinds):
        require(self.target.project() == self.project)
        if self.source_project:
            require(self.source.project() == self.source_project)
        a = self.source.capabilities()
        b = self.target.capabilities()
        for k in kinds:
            require(k in SUPPORTED and "read" in a[k])
            require({"create", "read", "search-type", "update"} <= b[k])

    def identity(self, key):
        return dict(system=SYSTEM, value=digest([self.namespace, key]))

    def mirror(self, resources, patient, check_grant=lambda: None):
        require(0 < len(resources) <= 32)
        rows = {address(r): r for r in resources}
        require(len(rows) == len(resources) and patient in rows)
        refs = {}
        old = {}
        for key, r in rows.items():
            linked(r, patient)
            identity = self.identity(key)
            prior = self.target.lookup(r["resourceType"], identity)
            old[key] = prior
            refs[key] = address(prior) if prior else "urn:uuid:" + str(uuid.uuid4())
        # Never repoint an existing copy from one patient to another.
        for prior in old.values():
            if prior:
                require(old[patient] is not None)
                linked(prior, refs[patient])
                require(any(t.get("system") == STAMP for t in prior["meta"]["tag"]))
        entries = []
        stamps = {}
        for key, r in rows.items():
            before = old[key]
            kind = r["resourceType"]
            identity = self.identity(key)
            stamps[key] = digest(r)
            if before and dict(system=STAMP, code=stamps[key]) in before.get(
                "meta", {}
            ).get("tag", []):
                continue
            value = remap(
                {k: v for k, v in r.items() if k not in ("id", "meta", "identifier")},
                refs,
                self.namespace,
            )
            value["identifier"] = [identity]
            value["meta"] = dict(tag=[dict(system=STAMP, code=stamps[key])])
            if r.get("meta", {}).get("security"):
                value["meta"]["security"] = r["meta"]["security"]
            if before:
                value["id"] = before["id"]
                version = rid(before["meta"]["versionId"])
                request = dict(
                    method="PUT", url=refs[key], ifMatch='W/"' + version + '"'
                )
                entries.append(dict(resource=value, request=request))
            else:
                condition = urlencode(dict(identifier=SYSTEM + "|" + identity["value"]))
                entries.append(
                    dict(
                        fullUrl=refs[key],
                        resource=value,
                        request=dict(method="POST", url=kind, ifNoneExist=condition),
                    )
                )
        if entries:
            check_grant()
            self.target.transaction(entries)
        saved = {}
        for key, r in rows.items():
            value = self.target.lookup(r["resourceType"], self.identity(key))
            require(
                value and dict(system=STAMP, code=stamps[key]) in value["meta"]["tag"]
            )
            saved[key] = value
        for v in saved.values():
            linked(v, address(saved[patient]))
        return dict(
            writes=len(entries),
            versions={
                k: dict(
                    target=address(v), version=v["meta"]["versionId"], source=stamps[k]
                )
                for k, v in saved.items()
            },
        )

    def sync(self, selection, check_grant=lambda: None):
        self.check({x["type"] for x in selection})
        patient = "Patient/" + next(
            r["id"] for r in selection if r["type"] == "Patient"
        )
        rows = [self.source.read(r["type"], r["id"]) for r in selection]
        result = self.mirror(rows, patient, check_grant)
        return result, rows

    def outbound(self, transfer, known=None, check_grant=lambda: None):
        require(transfer["purpose"] in PURPOSES)
        self.check({"Patient", "Task", "ExplanationOfBenefit"})
        capabilities = self.source.capabilities()["Task"]
        require({"create", "search-type"} <= capabilities)
        patient = "Patient/" + rid(transfer["patient"])
        eob = "ExplanationOfBenefit/" + rid(transfer["eob"])
        person = self.source.read("Patient", transfer["patient"])
        claim = self.source.read("ExplanationOfBenefit", transfer["eob"])
        linked(person, patient)
        linked(claim, patient)
        require(transfer["versions"][patient]["source"] == digest(person))
        require(transfer["versions"][eob]["source"] == digest(claim))
        identity = self.identity("outbound/" + transfer["id"])
        task = dict(
            resourceType="Task",
            status="requested",
            intent="order",
            identifier=[identity],
            code=dict(text=PURPOSES[transfer["purpose"]]),
            focus=dict(reference=eob),
            **{"for": dict(reference=patient)}
        )
        check_grant()
        result = (
            self.source.read("Task", known)
            if known
            else self.source.create_once(task, identity, check_grant)
        )
        require(
            identity in result["identifier"]
            and result["intent"] == "order"
            and result["focus"]["reference"] == eob
            and result["code"] == task["code"]
        )
        linked(result, patient)
        require(
            result["status"]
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
        snapshot = self.mirror([person, claim, result], patient, check_grant)
        return dict(task=result["id"], status=result["status"], snapshot=snapshot)
