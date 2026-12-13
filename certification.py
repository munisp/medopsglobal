"""Payer acceptance evidence assembled offline and rechecked at runtime."""

import datetime as dt
import hashlib
import json
import os
import re
import time
from pathlib import Path
from common import require
import enrollment

TESTS = {
    "270": "271",
    "276": "277",
    "278": "278-response",
    "820": "payment-response",
    "834": "enrollment-response",
    "835": "remittance deposit reconciliation",
    "837P": "999 277CA adjudication",
    "837I": "999 277CA adjudication",
    "837D": "999 277CA adjudication",
}


def matrix():
    guides = set(os.environ["EDI_GUIDES"].split(",")) | {"835"}
    require(guides <= TESTS.keys(), "Unknown payer transaction")
    return {k: ["approval", "negative", *TESTS[k].split()] for k in sorted(guides)}


def validate(records, start, end):
    required = matrix()
    require(set(records) == set(required))
    seen = set()
    for guide, cases in required.items():
        rec = records[guide]
        require(set(rec) == {"tested", "expires", "artifacts"})
        require(
            dt.date.fromisoformat(rec["tested"])
            <= start
            < end
            <= dt.date.fromisoformat(rec["expires"])
        )
        require(set(rec["artifacts"]) == set(cases))
        for digest in rec["artifacts"].values():
            require(
                re.fullmatch("[0-9a-f]{64}", digest) and digest not in seen,
                "Distinct acceptance records required",
            )
            seen.add(digest)


def template():
    import exchange

    return dict(
        route=exchange.route(),
        records={
            k: dict(tested="", expires="", artifacts=dict.fromkeys(cases, ""))
            for k, cases in matrix().items()
        },
    )


def collect(folder, today):
    import exchange

    root = Path(folder).resolve()
    doc = json.loads((root / "payer-matrix.json").read_text())
    require(doc["route"] == exchange.route(), "Wrong certification route")
    records = doc["records"]
    validate(records, today, today + dt.timedelta(days=1))
    for guide, rec in records.items():
        for case, digest in rec["artifacts"].items():
            path = root / f"{guide}-{case}.pdf"
            require(not path.is_symlink() and 0 < path.stat().st_size <= 32 * 1024**2)
            data = path.read_bytes()
            require(
                data.startswith(b"%PDF-")
                and hashlib.sha256(data).hexdigest() == digest,
                "Missing or altered payer record",
            )
    return records


def probe(tenant):
    """Never submit an enrollment or claim. A failed refresh supersedes prior success."""
    import edi_release, exchange

    require(
        tenant
        and tenant
        == os.environ.get("EDI_TENANT")
        == os.environ.get("AUTOMATION_TENANT")
    )
    pin = exchange.route()
    report = dict(
        route=pin,
        at=int(time.time()),
        verified=False,
        channels={},
        issue="Release permit unavailable",
    )
    try:
        permit = edi_release.verify(pin)
        report["expires"] = permit["expires"]
        report["permit"] = hashlib.sha256(os.environ["EDI_PERMIT"].encode()).hexdigest()
        report["issue"] = "Clearinghouse support or enrollment unconfirmed"
        if os.getenv("EDI_PROVIDER") == "stedi":
            report["channels"] = enrollment.verify()
        else:
            report["channels"] = {k: "SIGNED EVIDENCE ONLY" for k in matrix()}
        require(set(report["channels"]) == set(matrix()))
        report.update(verified=True, issue="")
    except Exception:
        pass
    return report


def status(s, tenant):
    import exchange

    r = s.get("certification", {})
    issue = "Refresh payer acceptance"
    if r and tenant == os.getenv("EDI_TENANT") == os.getenv("AUTOMATION_TENANT"):
        if (
            r["route"] != exchange.route()
            or r.get("permit")
            != hashlib.sha256(os.getenv("EDI_PERMIT", "").encode()).hexdigest()
        ):
            issue = "Permit or route changed" if r["verified"] else r["issue"]
        elif not 0 <= time.time() - r["at"] < 1800:
            issue = "Payer verification expired"
        elif not r["verified"]:
            issue = r["issue"]
        elif str(dt.datetime.now(dt.timezone.utc).date()) >= r["expires"]:
            issue = "Payer acceptance expired"
        else:
            issue = ""
    return dict(
        issue=issue,
        at=r.get("at"),
        expires=r.get("expires"),
        channels=r.get("channels", {}) if not issue else {},
    )


def refresh(change):
    tenant = os.getenv("EDI_TENANT")
    if (
        tenant
        and tenant == os.getenv("AUTOMATION_TENANT")
        and os.getenv("EDI_USAGE") == "P"
    ):
        change(
            tenant,
            "certification-monitor",
            "cert_refresh",
            {"_external": probe(tenant)},
        )


if __name__ == "__main__":
    import sys

    try:
        if sys.argv[1:] == ["template"]:
            print(json.dumps(template(), indent=2))
        else:
            r = probe(os.environ["EDI_TENANT"])
            print(json.dumps(r, indent=2))
            if not r["verified"]:
                raise SystemExit(2)
    except Exception:
        print('{"decision":"BLOCKED","reason":"Configure a single approved route"}')
        raise SystemExit(2)
