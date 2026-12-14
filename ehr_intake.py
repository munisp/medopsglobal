"""Translate an approved scheduled visit or 2027 evidence sample to internal review inputs."""

import ehr_auth
import argparse, json, datetime as dt, re, os
from pathlib import Path
import ehr_network, revenue_fhir, revenue_flow, health_ops
from common import require
from revenue_portfolio import ref


def siu(message, crosswalk):
    """Narrow HL7 v2.5.1 SIU^S12 profile. Alias from approved crosswalk only."""
    require(len(message) < 200000 and message.startswith("MSH|^~\\&|"))
    rows = [v.split("|") for v in message.strip().splitlines() if v]

    def one(kind):
        group = [r for r in rows if r[0] == kind]
        require(len(group) == 1)
        return group[0]

    header = one("MSH")
    require(header[8].split("^")[:2] == ["SIU", "S12"] and header[11] == "2.5.1")
    require(header[2:4] == [crosswalk["app"], crosswalk["facility"]])
    sch = one("SCH")
    person = one("PID")[3]
    require("~" not in person and person == crosswalk["external"])
    require(sch[25].split("^")[0] == "Booked")
    stamp = sch[11].split("^")[3]
    require(re.fullmatch(r"\d{14}[+-]\d{4}", stamp))
    when = dt.datetime.strptime(stamp, "%Y%m%d%H%M%S%z")
    appt = ref(sch[1].split("^")[0])
    patient = ref(crosswalk["patient"])
    cov = crosswalk["coverage"]
    require(
        cov["resourceType"] == "Coverage"
        and cov["beneficiary"]["reference"] == "Patient/" + patient
    )
    require(
        dt.date.fromisoformat(cov["period"]["start"])
        <= when.date()
        <= dt.date.fromisoformat(cov["period"]["end"])
    )
    data = [
        dict(resourceType="Patient", id=patient),
        dict(
            resourceType="Coverage",
            id=ref(cov["id"]),
            beneficiary=dict(reference="Patient/" + patient),
            status=cov["status"],
            payor=[dict(reference=x["reference"]) for x in cov["payor"]],
        ),
        dict(
            resourceType="Appointment",
            id=appt,
            status="booked",
            start=when.isoformat(),
            participant=[dict(actor=dict(reference="Patient/" + patient))],
        ),
    ]
    bundle = dict(
        resourceType="Bundle", type="collection", entry=[dict(resource=x) for x in data]
    )
    revenue_flow.schedule(bundle)
    return bundle


def intake(tenant, alias, job):
    prefix = ehr_network.routes(tenant)[alias]
    if job["kind"] == "SIU":
        return siu(job["message"], job["crosswalk"])
    cap = ehr_network.discover(tenant, alias)
    if job["kind"] == "Appointment":
        require(not cap["missing"]["Visit intake"])
        for key in ("appointment", "coverage", "patient"):
            ref(job[key])
        client = revenue_fhir.R4(
            os.environ[prefix + "URL"], ehr_auth.token(prefix)
        )
        return client.intake(job["appointment"], job["coverage"], job["patient"])
    require(
        job["kind"] == "Encounter"
        and {"Encounter", "Condition"} <= set(cap["advertised"])
    )
    encounters = {}
    findings = []
    require(0 < len(job["findings"]) <= 1000)
    for item in job["findings"]:
        cid = ref(item["condition"])
        patient = ref(item["patient"])
        r = ehr_network.request(tenant, alias, "Condition/" + cid)
        require(
            r["resourceType"] == "Condition"
            and r["id"] == cid
            and r["subject"]["reference"] == "Patient/" + patient
        )
        eid = None
        if "encounter" in r:
            link = r["encounter"]["reference"]
            eid = ref(link.split("/")[-1])
            require(link == "Encounter/" + eid)
            if eid not in encounters:
                visit = ehr_network.request(tenant, alias, link)
                require(
                    visit["resourceType"] == "Encounter"
                    and visit["id"] == eid
                    and visit["status"] == "finished"
                    and visit["subject"]["reference"] == "Patient/" + patient
                )
                date = visit["period"]["start"]
                require(re.fullmatch(r"\d{4}-\d{2}-\d{2}(T.+)?", date))
                encounters[eid] = dict(
                    id=eid,
                    member=patient,
                    service=date[:10],
                    mode=job["verified_modes"].get(eid, "unknown"),
                )
            require(encounters[eid]["member"] == patient)
        require(r.get("code", {}).get("coding"))
        findings.append(
            dict(
                id=cid,
                member=patient,
                service=item["service"],
                encounter=eid,
                source=item["source"],
                switched=item["switched"],
                documented=item["documented"],
            )
        )
    packet = dict(
        payment_year=2027, encounters=list(encounters.values()), rows=findings
    )
    health_ops.risk(packet)
    return packet


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tenant")
    cli.add_argument("alias")
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    try:
        job = json.loads(args.input.read_bytes())
        if job["kind"] == "SIU":
            require(
                args.tenant == os.environ["FHIR_TENANT"]
                and args.alias == job["crosswalk"]["app"]
            )
            result = siu(job["message"], job["crosswalk"])
        else:
            result = intake(args.tenant, args.alias, job)
        with os.fdopen(
            os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
        ) as f:
            json.dump(result, f)
    except Exception:
        raise SystemExit(
            "Intake held. Check authorization, resource relationships and profile."
        )
