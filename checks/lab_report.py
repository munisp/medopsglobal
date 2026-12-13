"""Check the two full scale artifacts and publish a compact, synthetic-only summary."""

import argparse, json
from pathlib import Path
from cms_v28 import digest
from common import require
from simulation_lab import PRESETS, run, targets
from lab_config import parameters


def verified(path, expected):
    row = json.loads(path.read_bytes())
    identifier = row.pop("run")
    require(
        digest(row) == identifier
        and row["synthetic"] is True
        and row["production_approved"] is False
    )
    require(row["inputs"] == parameters(dict(PRESETS[expected], size="Enterprise")))
    data = row["engines"]
    require(targets(data) == row["checks"])
    m = data["Healthcare market"]
    pay = data["Payers"]
    require(m["claims"] == 1000000000 and m["members"] == 10000000 and m["years"] == 10)
    for axis in ("plans", "specialties"):
        require(sum(x["claims"] for x in m[axis]) == m["claims"])
        require(sum(x["denied"] for x in m[axis]) == pay["denied"])
    require(pay["allowed_cents"] == pay["paid_cents"] + pay["unpaid_cents"])
    if expected == "Baseline":
        require(
            len(data["Workload"]["trials"]) >= 3
            and all(x["status"] != "Untested" for x in row["checks"])
        )
    return dict(
        run=identifier,
        inputs=row["inputs"],
        checks=row["checks"],
        market={k: v for k, v in m.items() if k not in ("plans", "audit")},
        payer=pay,
        workload=data["Workload"],
        clearinghouse=data["Clearinghouse"],
        clinical=data["Clinical review"],
        recovery=data["Recovery"],
        regulatory=data["Regulatory"],
        agent_count=len(data["Agent evaluation"]["agents"]),
        practice=data["Financial forecast"],
    )


def summary(base, review):
    report = dict(
        synthetic=True,
        production_approved=False,
        baseline=verified(base, "Baseline"),
        preflight=verified(review, "Preflight review"),
        practice_runs={},
    )
    for name, settings in PRESETS.items():
        row = run(dict(settings, size="Practice", virtual_users=20000))
        e = row["engines"]
        op = e["Company operations"]
        report["practice_runs"][name] = dict(
            run=row["run"],
            inputs=row["inputs"],
            failures=[x["name"] for x in row["checks"] if x["status"] == "Fail"],
            unmeasured=[x["name"] for x in row["checks"] if x["status"] == "Untested"],
            clinical=e["Clinical review"],
            workload=e["Workload"],
            business={k: v for k, v in op.items() if k != "monthly"},
            final_month=op["monthly"][-1],
        )
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("baseline", "review", "report"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    doc = summary(args.baseline, args.review)
    with args.report.open("x") as f:
        json.dump(doc, f, indent=2, allow_nan=False)
        f.write("\n")
