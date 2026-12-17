"""Small process-local heartbeat contract used by non-HTTP Kubernetes workers."""

import json, os, pathlib, sys, time


def path(role):
    root = pathlib.Path(os.getenv("MEDOPS_HEALTH_DIR", "/tmp"))
    return root / ("medops-" + role + "-health.json")


def beat(role):
    target = path(role)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({"role": role, "pid": os.getpid(), "at": time.time()}))
    os.replace(temporary, target)


def check(role, maximum=120):
    try:
        data = json.loads(path(role).read_text())
        return data["role"] == role and data["pid"] > 0 and 0 <= time.time() - data["at"] <= maximum
    except (OSError, ValueError, KeyError, TypeError):
        return False


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "beat":
        beat(sys.argv[2])
        raise SystemExit(0)
    if len(sys.argv) in (3, 4) and sys.argv[1] == "check":
        maximum = int(sys.argv[3]) if len(sys.argv) == 4 else 120
        raise SystemExit(0 if check(sys.argv[2], maximum) else 1)
    raise SystemExit("usage: healthcheck.py beat|check ROLE [MAX_AGE_SECONDS]")
