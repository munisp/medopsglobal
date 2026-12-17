"""Fail CI on aggregate or security/runtime-critical coverage regressions."""

import json, pathlib, sys

REQUIRED = {
    "access.py": 45,
    "worker.py": 75,
    "stream.py": 65,
    "readiness.py": 65,
    "integrations.py": 50,
}


def check(path):
    data = json.loads(pathlib.Path(path).read_text())
    errors = []
    total = data["totals"]["percent_covered"]
    if total < 76:
        errors.append("aggregate coverage %.2f%% is below 76%%" % total)
    for name, minimum in REQUIRED.items():
        matches = [summary for file, summary in ((f, v["summary"]) for f, v in data["files"].items()) if file.endswith("/" + name) or file == name]
        if not matches:
            errors.append(name + " missing from coverage report")
            continue
        actual = matches[0]["percent_covered"]
        if actual < minimum:
            errors.append("%s coverage %.2f%% is below %d%%" % (name, actual, minimum))
    return errors


if __name__ == "__main__":
    issues = check(sys.argv[1] if len(sys.argv) > 1 else "coverage.json")
    for issue in issues:
        print(issue, file=sys.stderr)
    raise SystemExit(2 if issues else 0)
