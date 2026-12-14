"""Partner-side R4 adapter for scheduled encounters, evidence and reconciliation tasks."""

import re
import requests
from cms_v28 import digest
from common import require
from revenue_flow import schedule
from revenue_partner import endpoint


def resource_id(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9.-]{1,64}", value))
    return value


class R4:
    def __init__(self, origin, token):
        self.origin = endpoint(origin)
        self.headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/fhir+json",
        }

    def read(self, kind, key):
        require(
            kind in ("Patient", "Coverage", "Appointment", "DocumentReference", "Task")
        )
        path = self.origin + "/" + kind + "/" + resource_id(key)
        response = requests.get(
            path, headers=self.headers, allow_redirects=False, timeout=(5, 20)
        )
        require(response.status_code == 200)
        row = response.json()
        require(row["resourceType"] == kind and row["id"] == key)
        return row

    def intake(self, appointment, coverage, patient):
        rows = [
            self.read(k, v)
            for k, v in (
                ("Appointment", appointment),
                ("Coverage", coverage),
                ("Patient", patient),
            )
        ]
        # Minimize the outbound bundle. Never pass name, address, narrative or attachment.
        fields = [("status", "start"), ("status",), ()]
        out = []
        for r, keep in zip(rows, fields):
            out.append({k: r[k] for k in ("resourceType", "id", *keep)})
        out[0]["participant"] = [
            dict(actor=dict(reference=x["actor"]["reference"]))
            for x in rows[0]["participant"]
            if x.get("actor", {}).get("reference", "").startswith("Patient/")
        ]
        out[1].update(
            beneficiary=dict(reference=rows[1]["beneficiary"]["reference"]),
            payor=[dict(reference=r["reference"]) for r in rows[1]["payor"]],
        )
        bundle = dict(
            resourceType="Bundle",
            type="collection",
            entry=[dict(resource=r) for r in out],
        )
        schedule(bundle)
        return bundle

    def documents(self, job, selection):
        require(job["kind"] == "Chart")
        body = job["body"]
        subject = body["task"]["for"]["reference"]
        require(set(selection) == set(body["requested"]))
        result = {}
        for name, key in selection.items():
            row = self.read("DocumentReference", key)
            require(
                row["subject"]["reference"] == subject
                and row["status"] == "current"
                and row.get("docStatus") in ("final", "amended")
                and row.get("content")
            )
            result[name] = digest([key, row])
        return dict(status="Retrieved", member=subject.split("/")[1], evidence=result)

    def writeback(self, job, lookup=False):
        """Create a staff task once. No mutations to the EHR financial ledger."""
        require(job["kind"] == "Writeback")
        body = job["body"]
        task = dict(body["task"])
        task["description"] = (
            "Verify adjudication "
            + body["adjudication"]
            + " in revenue operations before posting."
        )
        # Only accept endpoints with explicit update-as-create support.
        if not lookup:
            url = self.origin + "/Task/" + resource_id(task["id"])
            res = requests.put(
                url,
                json=task,
                headers={
                    **self.headers,
                    "If-None-Match": "*",
                    "Content-Type": "application/fhir+json",
                },
                allow_redirects=False,
                timeout=(5, 20),
            )
            require(res.status_code in (200, 201, 412))
        saved = self.read("Task", task["id"])
        require(
            all(
                saved[k] == task[k]
                for k in ("for", "focus", "intent", "description", "code")
            )
            and saved["status"] in ("requested", "accepted", "in-progress", "completed")
        )
        return dict(task=task["id"], status="Recorded")
