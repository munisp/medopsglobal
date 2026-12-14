"""Compare the original payment benchmark with every supplied shadow endpoint batch."""

import argparse, json
from pathlib import Path
from common import require
from checks.lab_validation import summarize
import simulation_lab


def load(path):
    return json.loads(path.read_bytes())


def campaign(screen, payment, drill, denial):
    report = summarize(screen, load(payment), load(drill))
    report["payment_checks"] = report.pop("checks")
    report["denial_trials"] = []
    misses = set()
    for path in denial:
        batch = load(path)
        require(batch["predictor"] == "Pre-filing denial")
        trial = summarize(screen, batch, load(drill))
        report["denial_trials"].append(
            dict(
                runs=batch["runs"],
                targets=[
                    c for c in trial["checks"] if c["scope"] == "Worst loopback trial"
                ],
            )
        )
        misses.update(row["name"] for row in trial["checks"] if row["status"] != "Pass")
    report["presets"] = {}
    for name, settings in simulation_lab.PRESETS.items():
        r = simulation_lab.run(dict(settings, paths=100))
        pay = r["engines"]["Payers"]
        lab = pay["cycle"]
        require(
            lab["cases"] == 100
            and lab["totals"]["gap"] == lab["steps"].get("recovered", 0)
        )
        report["presets"][name] = dict(
            run=r["run"],
            steps=lab["steps"],
            shadow=pay["shadow"],
            exceptions=[x["name"] for x in r["checks"] if x["status"] == "Fail"],
        )
    pay = report["payer"]
    m = pay["shadow"]
    require(
        m["n"] == pay["validation_claims"] == 100000000
        and m["tp"] + m["fn"] == pay["tp"] + pay["fn"]
    )
    if (m["precision"] or 0) < 0.90:
        misses.add("Shadow precision")
    if (m["recall"] or 0) < 0.95:
        misses.add("Shadow recall")
    misses.update(
        row["name"] for row in report["payment_checks"] if row["status"] != "Pass"
    )
    if report["postgres"]["lost"] or not report["postgres"]["within_1800s"]:
        misses.add("Replica promotion")
    report["misses"] = sorted(misses)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ["screen", "payment", "drill"]:
        parser.add_argument(name, type=Path)
    parser.add_argument("denial", type=Path, nargs="+")
    result = campaign(**vars(parser.parse_args()))
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(2 if result["misses"] else 0)
