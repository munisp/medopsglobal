"""Repository-local immutable dependency and workflow reference gate."""

import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def check():
    errors = []
    for name in ("requirements.txt", "optional.txt"):
        for number, raw in enumerate((ROOT / name).read_text().splitlines(), 1):
            line = raw.strip()
            if line and not line.startswith("#") and not re.fullmatch(r"[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?==[^\s=<>]+", line):
                errors.append("%s:%d is not exactly pinned" % (name, number))
    for number, line in enumerate((ROOT / "Dockerfile").read_text().splitlines(), 1):
        if line.startswith("FROM ") and "@sha256:" not in line:
            errors.append("Dockerfile:%d base image is not digest pinned" % number)
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if "uses:" in line:
                reference = line.split("uses:", 1)[1].strip()
                if not re.search(r"@[0-9a-f]{40}(?:\s|#|$)", reference):
                    errors.append("%s:%d action is not commit pinned" % (path.name, number))
    lock = ROOT / "mobile" / "package-lock.json"
    try:
        data = json.loads(lock.read_text())
        if data.get("lockfileVersion") != 3:
            raise ValueError()
    except (OSError, ValueError):
        errors.append("mobile package-lock.json v3 required")
    return errors


if __name__ == "__main__":
    issues = check()
    print("\n".join(issues) if issues else "Immutable dependency references verified")
    raise SystemExit(2 if issues else 0)
