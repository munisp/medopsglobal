"""Offline approval verification by default. Only --promote can change the database."""

import argparse, base64, json, os, re, subprocess, time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def check(condition):
    if not condition:
        raise ValueError(
            "Recovery held. Verify signed scope, freshness, fence, restore and replication."
        )


def verify(plan, policy, now, signatures):
    scope = policy["scope"]
    check(
        set(scope)
        == {"tenant", "primary", "recovery", "database", "replica", "replica_id"}
    )
    check(all(re.fullmatch("[a-z0-9][a-z0-9.-]{0,79}", s) for s in scope.values()))
    check(
        scope["primary"] != scope["recovery"]
        and scope["database"] != scope["replica_id"]
    )
    check(plan["scope"] == scope and plan["action"] == "promote-postgres-v1")
    check(all(type(plan[k]) == int for k in ("observed", "expires", "lag_seconds")))
    check(
        plan["observed"] <= now < plan["expires"] <= plan["observed"] + 300
        and 0 <= plan["lag_seconds"] <= 300
    )
    for key in ["writer_fenced_sha256", "restore_drill_sha256"]:
        check(re.fullmatch("[a-f0-9]{64}", plan[key]))
    check(plan["writer_fenced_sha256"] != plan["restore_drill_sha256"])
    data = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()
    keys = set()
    for role in ("security", "operations"):
        key = base64.b64decode(policy[role], validate=True)
        check(key not in keys)
        keys.add(key)
        Ed25519PublicKey.from_public_bytes(key).verify(
            base64.b64decode(signatures[role], validate=True), data
        )
    return scope


def doctl(*args):
    return subprocess.check_output(["doctl", "databases", "replica", *args], timeout=60)


def execute(envelope, policy, journal=None, run=doctl):
    p = envelope["plan"]
    s = verify(p, policy, int(time.time()), envelope["signatures"])
    if journal is None:
        return "Verified offline only"
    args = (s["database"], s["replica"])
    info = json.loads(run("get", *args, "--output", "json"))
    if type(info) == list:
        check(len(info) == 1)
        info = info[0]
    check(
        info["id"] == s["replica_id"]
        and info["region"] == s["recovery"]
        and info["name"] == s["replica"]
        and info["status"] == "online"
    )
    verify(p, policy, int(time.time()), envelope["signatures"])
    with (journal / s["replica_id"]).open("x") as f:
        json.dump(envelope, f)
        f.flush()
        os.fsync(f.fileno())
    fd = os.open(journal, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    check(time.time() < p["expires"])
    run("promote", *args)
    return "Promotion requested. Keep traffic closed pending independent database and application verification."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("envelope", type=Path)
    parser.add_argument("--promote", action="store_true")
    args = parser.parse_args()
    root = Path("/etc/medops")
    print(
        execute(
            json.loads(args.envelope.read_bytes()),
            json.loads((root / "recovery-policy.json").read_bytes()),
            Path("/var/lib/medops/promotions") if args.promote else None,
        )
    )
