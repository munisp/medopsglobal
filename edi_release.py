"""Offline approval is issued by a separate release authority."""

import certification
import json, os, base64, re, datetime as dt
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from x12 import check

GATES = "licensing companion_guides clearinghouse enrollment payer_testing independent_privacy independent_security disaster_recovery eft pilot specialty_validation".split()


def verify(pin, now=None):
    e = os.environ
    now = now or dt.datetime.now(dt.timezone.utc).date()
    try:
        payload = base64.b64decode(e["EDI_PERMIT"], validate=True)
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(e["EDI_AUTHORITY"], validate=True)
        )
        key.verify(base64.b64decode(e["EDI_SIGNATURE"], validate=True), payload)
        p = json.loads(payload)
        start, end = map(dt.date.fromisoformat, (p["issued"], p["expires"]))
        certification.validate(p["payer_matrix"], start, end)
        check(start <= now < end and (end - start).days <= 90)
        check(
            p["route"] == pin
            and p["image"] == e["IMAGE"]
            and re.fullmatch(r".+@sha256:[0-9a-f]{64}", p["image"])
        )
        check(p["target"] == e["PUBLIC_URL"] and p["target"].startswith("https://"))
        check(p["ruleset"] == e["EDI_RULESET"] and p["ruleset"].strip())
        check(
            p["owner"].strip().casefold() != p["reviewer"].strip().casefold()
            and p["owner"].strip()
            and p["reviewer"].strip()
        )
        check(all(re.fullmatch("[a-f0-9]{64}", p["evidence"][g]) for g in GATES))
        check(
            e["EDI_LIVE"] == "authorized"
            and e["EDI_ENROLLMENT"].strip()
            and e["EDI_USAGE"] == "P"
        )
        check(e["EDI_TENANT"] == e["AUTOMATION_TENANT"] and e["EDI_PAYER"].strip())
        check(
            all(
                e["EDI_" + k].strip()
                for k in (
                    "KEY",
                    "VALIDATOR_KEY",
                    "FILE_KEY",
                    "GUIDES",
                    "SENDER",
                    "RECEIVER",
                )
            )
        )
        check(e["EDI_VALIDATOR"].startswith("https://"))
        if e["EDI_PROVIDER"] == "stedi":
            import enrollment

            enrollment.configuration()
            check(
                e["EDI_PARTNERSHIP"].strip()
                and e["EDI_POLL"] == "1"
                and e["EDI_DOWNLOAD_HOSTS"].strip()
                and e["EDI_START"].strip()
            )
        else:
            check(
                e["EDI_PROVIDER"] == "partner" and e["EDI_URL"].startswith("https://")
            )
        from coding import catalog

        codes = catalog(e["EDI_CATALOG"], e["EDI_CATALOG_SHA"])
        systems = {
            system
            for (system, _), periods in codes.items()
            if any(a <= now <= b for a, b, _ in periods)
        }
        for kind, required in {
            "837P": "PROC DX POS MOD",
            "837I": "DX PROC REV PCS",
            "837D": "CDT",
        }.items():
            if kind in e["EDI_GUIDES"].split(","):
                check(set(required.split()) <= systems)
        return p
    except Exception:
        raise ValueError("Live EDI approval missing, invalid or expired") from None


def candidate(folder):
    import exchange, commission

    e = os.environ
    today = dt.datetime.now(dt.timezone.utc).date()
    check(
        not commission.evidence(folder, e["IMAGE"], today),
        "Incomplete acceptance package",
    )
    d = json.loads((Path(folder) / "acceptance.json").read_text())
    records = certification.collect(folder, today)
    return dict(
        payer_matrix=records,
        route=exchange.route(),
        image=e["IMAGE"],
        target=e["PUBLIC_URL"],
        ruleset=e["EDI_RULESET"],
        owner=d["records"]["pilot"]["owner"],
        reviewer=d["records"]["pilot"]["reviewer"],
        issued=str(today),
        expires=min(
            [str(today + dt.timedelta(days=90))]
            + [d["records"][g]["expires"] for g in commission.GATES]
            + [rec["expires"] for rec in records.values()]
        ),
        evidence={g: d["records"][g]["sha256"] for g in GATES},
    )


if __name__ == "__main__":
    import sys

    print(json.dumps(candidate(sys.argv[1]), sort_keys=True))
