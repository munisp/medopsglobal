"""Create an empty acceptance workspace or run the MedOps + IQ release review."""

import argparse, hashlib, base64, datetime as dt, json, os
from pathlib import Path
import billing, certification, commission, iq_bridge, iq_evidence
from common import require
from cms_v28 import digest


def products():
    bundles = [billing.bundle(p) for p in billing.PLANS]
    require(all(bundles), "Invalid subscription bundle")
    return sorted(set().union(*bundles))


def save(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, indent=2, sort_keys=True)


def scaffold(path):
    path = Path(path).resolve()
    require(
        not path.is_relative_to(Path(__file__).resolve().parent),
        "Use a protected directory outside the repository",
    )
    required = products()
    guides = certification.matrix()
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    save(
        path / "acceptance.json",
        dict(
            image=os.getenv("IMAGE", ""),
            target=os.getenv("PUBLIC_URL", ""),
            records={
                k: dict(
                    owner="",
                    reviewer="",
                    ticket="",
                    status="pending",
                    verified="",
                    expires="",
                    sha256="",
                    report_sha256="",
                )
                for k in commission.GATES
            },
        ),
    )
    save(path / "payer-matrix.json", certification.template())
    files = [k + ".pdf" for k in commission.GATES] + ["capacity.json", "recovery.json"] + [
        f"{k}-{x}.pdf" for k, v in guides.items() for x in v
    ]
    for product in required:
        sub = path / "iq" / product
        sub.mkdir(mode=0o700, parents=True)
        save(
            sub / "scope.json",
            dict(
                tenant=os.getenv("AUTOMATION_TENANT", ""),
                image=os.getenv("IMAGE", ""),
                product=product,
                scope="",
                approved=False,
                issued="",
                expires="",
            ),
        )
        files.extend(
            f"iq/{product}/{k}.pdf"
            for k in iq_bridge.SHARED + iq_bridge.PRODUCTS[product]
        )
        files.append(f"iq/{product}/signed.json")
        if product != "Revenue":
            files.append(f"iq/{product}/qualification.json")
    save(path / "required-files.json", files)
    return dict(decision="PENDING", products=required, files=len(files))


def check_iq(folder, today, stored=None):
    problems = []
    try:
        required = products()
        tenant = os.environ["AUTOMATION_TENANT"]
        keys = {
            base64.b64decode(os.environ[k], validate=True)
            for k in ("MEDOPS_IQ_AUTHORITY", "MEDOPS_SLO_AUTHORITY", "EDI_AUTHORITY")
        }
        require(tenant and len(keys) == 3 and all(len(k) == 32 for k in keys))
    except Exception:
        return [
            "Check subscription bundles, tenant and three distinct public authorities"
        ]
    for product in required:
        try:
            path = Path(folder) / "iq" / product
            packet = json.loads((path / "signed.json").read_bytes())
            r = iq_bridge.verify(packet, tenant, today)
            require(r["product"] == product and r == iq_evidence.assemble(path))
            if product != "Revenue":
                require(r.get("qualification"))
            if stored is not None:
                require(digest(packet) == digest(stored[product]["packet"]))
        except Exception:
            problems.append(
                product + " approval missing, stale, altered or not installed"
            )
    return problems


def installed(folder, today):
    import psycopg

    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5) as c:
        c.read_only = True
        body = c.execute(
            "SELECT body FROM spaces WHERE tenant=%s",
            (os.environ["AUTOMATION_TENANT"],),
        ).fetchone()[0]
        return check_iq(folder, today, json.loads(body).get("product_evidence", {}))


def inventory(folder):
    root = Path(folder).resolve()
    doc = json.loads((root / "acceptance.json").read_bytes())
    matrix = json.loads((root / "payer-matrix.json").read_bytes())
    expected = {k + ".pdf": doc["records"][k]["sha256"] for k in commission.GATES}
    for kind in ("capacity", "recovery"):
        expected[kind + ".json"] = doc["records"][kind].get("report_sha256", "")
    for guide, items in certification.matrix().items():
        for case in items:
            expected[f"{guide}-{case}.pdf"] = matrix["records"][guide]["artifacts"][
                case
            ]
    missing = []
    mismatched = []
    proposed = {}
    for product in products():
        for name in iq_bridge.SHARED + iq_bridge.PRODUCTS[product]:
            expected[f"iq/{product}/{name}.pdf"] = None
        for name in (
            ["signed.json"]
            if product == "Revenue"
            else ["qualification.json", "signed.json"]
        ):
            expected[f"iq/{product}/{name}"] = None
    for name, prior in sorted(expected.items()):
        path = root / name
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(root)
            or not 0 < path.stat().st_size <= 32 * 1024**2
        ):
            missing.append(name)
            continue
        with path.open("rb") as stream:
            if name.endswith(".pdf") and stream.read(5) != b"%PDF-":
                mismatched.append(name)
                continue
            stream.seek(0)
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
        if prior and sha != prior:
            mismatched.append(name)
        elif prior == "":
            proposed[name] = sha
    return dict(
        decision="INVENTORY ONLY",
        missing=missing,
        mismatched=mismatched,
        proposed_sha256=proposed,
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("action", choices=["init", "inventory", "check"])
    a.add_argument("folder")
    a.add_argument("--online", action="store_true")
    args = a.parse_args()
    if args.action == "inventory":
        try:
            report = inventory(args.folder)
        except Exception:
            raise SystemExit(
                "Review acceptance and payer matrix structure against configured guides."
            )
    elif args.action == "init":
        try:
            report = scaffold(args.folder)
        except Exception:
            raise SystemExit(
                "Use a new protected folder outside Git and set valid EDI_GUIDES and subscription bundles."
            )
    else:
        issues = commission.check(args.folder, args.online)
        report = dict(
            decision="BLOCKED" if issues else "READY FOR RELEASE REVIEW", issues=issues
        )
    print(json.dumps(report, indent=2))
    if report["decision"] == "BLOCKED":
        raise SystemExit(2)
