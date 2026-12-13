"""Replay the same synthetic cohort with progressively missing supporting evidence."""

import json, sys, copy, random
from pathlib import Path
from pop_engine import analyze
from common import require


def exercise(folder):
    packet = json.loads((folder / "packet.json").read_bytes())
    require(packet["synthetic"] is True)
    plan = json.loads((folder / "cohort.json").read_bytes())
    report = []
    for fraction in [1, 0.5, 0]:
        rng = random.Random(451)
        p = copy.deepcopy(packet)
        for x in p["context"].values():
            x["signals"] = [
                s
                for s in x["signals"]
                if s["direction"] != "support" or rng.random() < fraction
            ]
        result = analyze(plan, p)
        report.append(
            dict(
                retention=fraction,
                guard=result["guard"],
                retrievals=result["retrievals"],
                discovery=sum(q["kind"] == "Discovery" for q in result["queue"]),
            )
        )
    require(report[-1]["guard"]["mode"] in ["claims", "hold"])
    return report


if __name__ == "__main__":
    print(json.dumps(exercise(Path(sys.argv[1]))))
