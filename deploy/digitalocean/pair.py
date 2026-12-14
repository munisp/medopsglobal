"""Check both contexts. Explicit --install initializes a fresh pair only."""

import subprocess as sp, json, argparse, re, time
from pathlib import Path
import yaml

CHART = Path(__file__).resolve().parents[1] / "iq-payer"


def require(ok):
    if not ok:
        raise ValueError("Regional deployment or posture mismatch")


def run(*args, stdin=None):
    return sp.check_output(args, text=True, input=stdin, timeout=690)


def cluster(site, ns, *args):
    return json.loads(
        run(
            "kubectl",
            "--context",
            site["context"],
            "-n",
            ns,
            "get",
            *args,
            "-o",
            "json"
        )
    )


def ready(obj):
    return any(
        c["type"] == "Ready" and c["status"] == "True"
        for c in obj["status"].get("conditions", [])
    )


def monitor(site, ns, release, expected, image):
    spec = cluster(site, ns, "deployment", release)
    pods = cluster(site, ns, "pods", "-l", "app=" + release)["items"]
    require(
        spec["spec"]["replicas"]
        == spec["status"].get("availableReplicas", 0)
        == expected
        == len(pods)
    )
    require(
        len({p["spec"]["nodeName"] for p in pods}) == min(3, expected)
        or expected > 3
        and len({p["spec"]["nodeName"] for p in pods}) >= 3
    )
    for pod in pods:
        ps = pod["spec"]
        require(
            ready(pod)
            and not pod["metadata"].get("deletionTimestamp")
            and ps["automountServiceAccountToken"] is False
        )
        c = ps["containers"][0]
        require(
            c["image"] == image
            and c["securityContext"]["readOnlyRootFilesystem"]
            and c["securityContext"]["allowPrivilegeEscalation"] is False
        )
    if expected:
        require(
            cluster(site, ns, "pdb", release + "-availability")["status"][
                "currentHealthy"
            ]
            >= expected
        )


def process(config, install):
    ns, name = config["namespace"], config["release"]
    require(all(re.fullmatch("[a-z][a-z0-9-]{0,48}", v) for v in (ns, name)))
    ids = set()
    jobs = []
    for role, peer in [("standby", "primary"), ("primary", "standby")]:
        site = config[role]
        uid = cluster(site, ns, "namespace", "kube-system")["metadata"]["uid"]
        require(uid == site["uid"] and uid not in ids)
        ids.add(uid)
        nodes = cluster(site, ns, "nodes")["items"]
        require(
            len([n for n in nodes if ready(n) and not n["spec"].get("unschedulable")])
            >= 3
        )
        require(
            all(
                n["metadata"]["labels"]["topology.kubernetes.io/region"]
                == site["region"]
                for n in nodes
            )
        )
        v = dict(
            config["values"],
            regionalRole=role,
            site=site["region"],
            peerSite=config[peer]["region"],
        )
        values = yaml.safe_dump(v)
        opts = [
            name,
            str(CHART),
            "--kube-context",
            site["context"],
            "-n",
            ns,
            "-f",
            "-",
        ]
        rendered = run("helm", "template", *opts, stdin=values)
        if install:
            run(
                "kubectl",
                "--context",
                site["context"],
                "-n",
                ns,
                "create",
                "--dry-run=server",
                "-f",
                "-",
                stdin=rendered,
            )
        jobs.append(
            (site, opts, values, 0 if role == "standby" else int(v["replicas"]))
        )
    for site, opts, values, count in jobs:
        if install:
            run(
                "helm",
                "install",
                *opts,
                "--atomic",
                "--wait",
                "--timeout",
                "10m",
                stdin=values
            )
        monitor(site, ns, name, count, config["values"]["image"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args()
    try:
        process(json.loads(args.config.read_bytes()), args.install)
    except Exception:
        print("medops_iq_pair_healthy 0")
        raise
    print("medops_iq_pair_healthy 1")
    print("medops_iq_pair_verified_seconds", int(time.time()))
