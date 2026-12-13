"""Operator-run synthetic acceptance tests for actual configured inference endpoints."""

import os, datetime as dt, json
from experience import GROUPS, VALUES
from model_router import routes, language_report

cases = [
    (
        f"show {status.lower()} {measure} by {group}",
        dict(group=group, measure=measure, status=status),
    )
    for group in GROUPS
    for status, measure in (("Open", "count"), ("All", "fees"), ("Closed", "billed"))
]


def run():
    names = routes()
    results = {}
    for name in names:
        correct = 0
        for question, answer in cases:
            got, _ = language_report(
                question,
                dict(group="owner", status="Open", measure="balance"),
                GROUPS,
                VALUES,
                [name],
            )
            correct += got == answer
        results[name] = dict(correct=correct, cases=len(cases))
    return dict(
        kind="model_eval",
        image=os.getenv("IMAGE"),
        tenant=os.getenv("AUTOMATION_TENANT"),
        date=str(dt.date.today()),
        evaluated=results,
        passed=set(names) >= {"ergo", "qwen", "llama"}
        and all(v["correct"] == len(cases) for v in results.values()),
    )


if __name__ == "__main__":
    report = run()
    print(json.dumps(report))
    raise SystemExit(0 if report["passed"] else 2)
