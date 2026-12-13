"""File-specific release and independently attested receipts. Disabled by default."""

import base64, os, json, re, datetime as dt
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from common import require, text, find
import pathways, filing, idss, iq_bridge
from cms_v28 import digest

ACTIONS = {"reg_stage", "reg_approve", "reg_cancel", "reg_publish", "reg_response"}
CHECKS = {
    "Quality": {
        "license",
        "measure_certification",
        "audit",
        "validation",
        "organization",
    },
    "Risk": {
        "enrollment",
        "companion_guide",
        "coding",
        "encounter_validation",
        "authorization",
    },
}
TERMINAL = {"Cancelled", "Rejected", "Accepted", "Partial"}


def verify(packet, authority):
    try:
        key = base64.b64decode(os.environ[authority], validate=True)
        require(
            all(
                key != base64.b64decode(os.environ[k], validate=True)
                for k in (
                    "MEDOPS_IQ_AUTHORITY",
                    "MEDOPS_RECEIPT_AUTHORITY",
                    "MEDOPS_FILING_AUTHORITY",
                )
                if k != authority
            )
        )
        raw = base64.b64decode(packet["payload"], validate=True)
        Ed25519PublicKey.from_public_bytes(key).verify(
            base64.b64decode(packet["signature"], validate=True), raw
        )
        return json.loads(raw)
    except Exception:
        raise ValueError("Independent authority verification failed") from None


def validate(m, tenant, plan, area, t):
    require(
        m["kind"] == "MedOps-filing-1"
        and m["tenant"] == tenant == os.environ["AUTOMATION_TENANT"]
    )
    require(
        m["product"] == area == filing.ROUTES[m["route"]]
        and m["period"] == plan["period"]
    )
    require(m["image"] == os.environ["IMAGE"] and m["usage"] == "P")
    require(m["route"] in os.environ["MEDOPS_FILING_ROUTES"].split(","))
    require(m["profile"] in os.environ["MEDOPS_FILING_PROFILES"].split(","))
    require(
        type(m["count"]) is int and m["count"] > 0 and set(m["checks"]) == CHECKS[area]
    )
    require(len(set(m["checks"].values())) == len(CHECKS[area]))
    for v in [
        m["source"],
        m["payload"],
        m["profile"],
        m["control"],
        *m["checks"].values(),
    ]:
        require(re.fullmatch("[0-9a-f]{64}", v))
    require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,119}", m["filename"]))
    start, end = map(dt.date.fromisoformat, (m["issued"], m["expires"]))
    require(
        start <= t < end <= start + dt.timedelta(days=30),
        "Expired or premature approval",
    )
    if area == "Quality":
        require(
            m["archive"] == idss.ARCHIVE
            and m["format"] in idss.LINES
            and m["period"] == "2026"
        )
    else:
        require(
            m["format"] in ("837P", "837I")
            and plan["segment"] == "Medicare Advantage"
            and pathways.scores(plan)
        )
    release = plan["signoffs"][area]
    require(
        release["digest"] == m["report"]
        and release["approval"] == m["approval"]
        and release["exports"]
    )


def storage():
    root = Path(os.environ["MEDOPS_FILING_ROOT"])
    require(root.is_absolute() and root.is_dir() and not root.is_symlink())
    return root


def artifact(folder, sha):
    require(re.fullmatch("[0-9a-f]{64}", sha))
    f = storage() / folder / sha
    require(not f.parent.is_symlink())
    require(f.is_file() and not f.is_symlink() and 0 < f.stat().st_size <= 16 * 1024**2)
    raw = f.read_bytes()
    require(filing.sha(raw) == sha, "File digest changed")
    return raw


def deliver(m):
    require(
        os.getenv("MEDOPS_FILING_LIVE") == "authorized"
        and not os.getenv("MEDOPS_PILOT")
        and os.getenv("MODE") == "deployed",
        "Production handoff disabled",
    )
    root = storage()
    wire = artifact("staging", m["payload"])
    target = root / m["route"] / m["filename"]
    journal = root / "journal" / m["payload"]
    require(not journal.parent.is_symlink() and not target.parent.is_symlink())
    # A durable exclusive reservation survives a process crash or a pickup that removes the file.
    require(
        not journal.exists() and not target.exists(),
        "Check existing handoff before retry",
    )
    with journal.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(wire)
        f.flush()
        os.fsync(f.fileno())
    sync(journal.parent)
    os.link(journal, target)
    sync(target.parent)


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def receipt_stage(product, state, stage, result):
    require(result in ("Accepted", "Rejected", "Partial"))
    if product == "Risk":
        allowed = {
            "Handoff": {"TA1", "999"},
            "TA1": {"999"},
            "999": {"277CA"},
            "277CA": {"MAO-002"},
        }
        final = "MAO-002"
    else:
        allowed = {"Handoff": {"IDSS import"}, "IDSS import": {"IDSS submission"}}
        final = "IDSS submission"
    require(stage in allowed.get(state, set()), "Unexpected acknowledgment stage")
    return result if result != "Accepted" or stage == final else stage


def response(row, packet, t, tenant):
    m = row["manifest"]
    a = verify(packet, "MEDOPS_RECEIPT_AUTHORITY")
    require(
        a["kind"] == "MedOps-response-1"
        and a["tenant"] == tenant
        and a["filing"] == row["id"]
        and a["payload"] == m["payload"]
        and a["control"] == m["control"]
    )
    day = dt.date.fromisoformat(a["day"])
    prior = row["history"][-1]
    require(dt.date.fromisoformat(prior.get("received", prior["day"])) <= day <= t)
    artifact("receipts", a["evidence"])
    stage = a["stage"]
    result = a["result"]
    require(result in ("Accepted", "Rejected", "Partial"))
    state = row["state"]
    if state == "Approved":
        # A regulator acknowledgment can reconcile a pickup followed by DB rollback.
        artifact("journal", m["payload"])
        state = "Handoff"
    require(not any(e.get("evidence") == a["evidence"] for e in row["history"]))
    row["state"] = receipt_stage(m["product"], state, stage, result)
    return dict(
        recovered=prior["action"] == "reg_approve",
        received=str(day),
        stage=stage,
        result=result,
        evidence=a["evidence"],
        reference=text(a, "reference", 100),
        attestation=packet,
    )


def apply(s, op, p, actor, live, t, tenant):
    require(
        live and not os.getenv("MEDOPS_PILOT"),
        "Production regulatory workspace required",
    )
    plan = find(s["populations"], p)
    area = text(p, "product")
    require(area in pathways.AREAS)
    rows = plan.setdefault("filings", [])
    event = dict(action=op, actor=actor, day=str(t), ticket=text(p, "ticket"))
    if op == "reg_stage":
        packet = json.loads(text(p, "packet", 24000))
        m = verify(packet, "MEDOPS_FILING_AUTHORITY")
        validate(m, tenant, plan, area, t)
        check_report(s, plan, m, t, tenant)
        verify_files(s, plan, m, t, tenant)
        for other in s["populations"]:
            for old in other.get("filings", []):
                o = old["manifest"]
                require(old["id"] != digest(m), "Approval already used")
                if old["state"] == "Cancelled":
                    continue
                require(
                    m["payload"] != o["payload"]
                    and (
                        m["control"] != o["control"]
                        or old["state"] in ("Rejected", "Partial")
                    ),
                    "File or control already staged",
                )
        rows.append(
            dict(
                id=digest(m), manifest=m, permit=packet, state="Staged", history=[event]
            )
        )
        return
    row = find(rows, dict(id=p["filing"]))
    m = row["manifest"]
    require(m["product"] == area)
    state = row["state"]
    if op == "reg_response":
        event.update(response(row, json.loads(text(p, "packet", 24000)), t, tenant))
    elif op == "reg_cancel":
        require(
            state in ("Staged", "Approved")
            and not (storage() / "journal" / m["payload"]).exists()
        )
        row["state"] = "Cancelled"
    else:
        require(verify(row["permit"], "MEDOPS_FILING_AUTHORITY") == m)
        validate(m, tenant, plan, area, t)
        check_report(s, plan, m, t, tenant)
        if op == "reg_approve":
            require(
                state == "Staged" and actor != row["history"][0]["actor"],
                "Separate reviewer required",
            )
            row["state"] = "Approved"
        else:
            require(
                op == "reg_publish"
                and state == "Approved"
                and actor == row["history"][-1]["actor"]
                and text(p, "check") == m["payload"]
            )
            verify_files(s, plan, m, t, tenant)
            deliver(m)
            row["state"] = "Handoff"
    row["history"].append(event)


def check_report(s, plan, m, t, tenant):
    area = m["product"]
    tasks, details = pathways.summary(plan, area, pathways.evidence(s, tenant, t), t)
    require(
        not pathways.ready(plan, area, tasks)
        and digest(pathways.report(plan, area, tasks, details, tenant)) == m["report"]
        and pathways.validate_release(s, plan, area, tenant, t) == m["approval"],
        "Recheck the current approved report",
    )


def visible(plan, area):
    return [
        dict(
            id=r["id"],
            state=r["state"],
            manifest=r["manifest"],
            history=[
                {k: v for k, v in e.items() if k != "attestation"} for e in r["history"]
            ],
        )
        for r in plan.get("filings", [])
        if r["manifest"]["product"] == area
    ]


def verify_files(s, plan, m, t, tenant):
    area = m["product"]
    tasks, details = pathways.summary(plan, area, pathways.evidence(s, tenant, t), t)
    export = dict(
        report=pathways.report(plan, area, tasks, details, tenant),
        approval=plan["signoffs"][area],
    )
    for sha in m["checks"].values():
        artifact("evidence", sha)
    if area == "Quality":
        evidence = iq_bridge.verify(s["product_evidence"][area]["packet"], tenant, t)[
            "evidence"
        ]
        require(
            m["checks"]["license"] == evidence["measure_rights"]
            and m["checks"]["measure_certification"]
            == evidence["measure_certification"]
        )
    profile = json.loads(artifact("staging", m["profile"]))
    source = artifact("staging", m["source"])
    archive = artifact("staging", idss.ARCHIVE) if area == "Quality" else None
    built, wire = filing.prepare(export, profile, source, archive)
    require(
        built == m and wire == artifact("staging", m["payload"]),
        "Staged content differs from reviewed data",
    )
