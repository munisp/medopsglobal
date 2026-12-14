"""Check a named payer cluster and optionally roll out its pinned Helm release."""

import argparse, datetime as dt, json, re, subprocess
from pathlib import Path
import yaml
from common import require
from cms_v28 import digest


def zonemap(nodes):
    zones = {}
    for n in nodes:
        spec = n["spec"]
        labels = n["metadata"]["labels"]
        if spec.get("unschedulable") or any(
            x["effect"] in ("NoSchedule", "NoExecute") for x in spec.get("taints", [])
        ):
            continue
        if not any(
            x["type"] == "Ready" and x["status"] == "True"
            for x in n["status"]["conditions"]
        ):
            continue
        zone = labels.get("topology.kubernetes.io/zone")
        if zone:
            zones[n["metadata"]["name"]] = zone
    require(len(set(zones.values())) >= 3, "Three schedulable zones required")
    return zones


def assess(values, dep, pods, zones, budget):
    desired = values["replicas"]
    require(desired >= 3 and dep["spec"]["replicas"] == desired)
    status = dep["status"]
    require(
        status["observedGeneration"] == dep["metadata"]["generation"]
        and all(
            status[k] == desired
            for k in ("availableReplicas", "readyReplicas", "updatedReplicas")
        )
    )
    require(
        budget["spec"]["maxUnavailable"] == 1
        and budget["status"]["currentHealthy"] >= desired
    )
    active = [p for p in pods if not p["metadata"].get("deletionTimestamp")]
    require(len(active) == desired)
    locations = set()
    for p in active:
        spec = p["spec"]
        require(
            p["status"]["phase"] == "Running"
            and any(
                c["type"] == "Ready" and c["status"] == "True"
                for c in p["status"]["conditions"]
            )
        )
        require(spec["automountServiceAccountToken"] is False)
        container = next(c for c in spec["containers"] if c["name"] == "iq")
        env = {e["name"]: e.get("value") for e in container["env"]}
        require(
            container["image"] == values["image"]
            and env["IMAGE"] == values["image"]
            and env["IQ_HARDENED"] == "1"
            and env["IQ_TENANT"] == values["tenant"]
        )
        require(
            env["IQ_CONTRACT_END"] == values["contractEnd"]
            and container["securityContext"]["readOnlyRootFilesystem"]
        )
        locations.add(zones[spec["nodeName"]])
    require(len(locations) >= 3)
    return dict(
        image=values["image"],
        ready=len(active),
        zones=len(locations),
        configuration=digest(values),
        production_approved=False,
    )


def check(args):
    for v in (args.namespace, args.release):
        require(re.fullmatch("[a-z][a-z0-9-]{0,39}", v))
    require(
        args.namespace
        not in ("default", "kube-system", "kube-public", "kube-node-lease")
        and args.context.strip()
        and not args.context.startswith("-")
    )
    raw = args.values.read_bytes()
    config = yaml.safe_load(raw)
    require(
        config["hardened"] is True
        and type(config["replicas"]) == int
        and config["replicas"] >= 3
    )
    require(
        config["tenant"] == args.tenant
        and config["image"] == args.image
        and re.fullmatch(r".+@sha256:[a-f0-9]{64}", args.image)
    )
    require(
        dt.datetime.now(dt.timezone.utc).date()
        <= dt.date.fromisoformat(config["contractEnd"])
    )
    require(config["accessPolicySecret"] != config["runtimeSecret"])

    def run(cmd, data=None):
        return subprocess.run(
            cmd,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=900,
        ).stdout

    k = [
        "kubectl",
        "--context",
        args.context,
        "--namespace",
        args.namespace,
        "--request-timeout=30s",
    ]

    def get(*params):
        return json.loads(run(k + ["get", *params, "-o", "json"]))

    require(get("namespace", args.namespace)["metadata"]["uid"] == args.namespace_uid)
    zones = zonemap(get("nodes")["items"])
    chart = str(Path(__file__).resolve().parents[1] / "deploy" / "iq-payer")
    options = [args.release, chart, "--namespace", args.namespace, "-f", "-"]
    rendered = run(["helm", "template", *options], raw)
    binding = digest(
        [
            args.context,
            args.namespace,
            args.namespace_uid,
            args.release,
            config,
            rendered.decode(),
        ]
    )
    if args.mode == "preflight":
        run(k + ["apply", "--dry-run=server", "-f", "-"], rendered)
        return dict(
            stage="server dry run",
            zones=len(set(zones.values())),
            configuration=digest(config),
            deployment_digest=binding,
            production_approved=False,
        )
    if args.mode == "deploy":
        require(args.approved_config == binding)
        run(k + ["apply", "--dry-run=server", "-f", "-"], rendered)
        run(
            [
                "helm",
                "upgrade",
                "--install",
                *options,
                "--kube-context",
                args.context,
                "--atomic",
                "--wait",
                "--timeout",
                "10m",
            ],
            raw,
        )
    result = assess(
        config,
        get("deployment", args.release),
        get("pods", "-l", "app=" + args.release)["items"],
        zonemap(get("nodes")["items"]),
        get("pdb", args.release + "-availability"),
    )

    return dict(result, deployment_digest=binding)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("preflight", "deploy", "verify"))
    for field in (
        "context",
        "namespace",
        "namespace-uid",
        "release",
        "tenant",
        "image",
    ):
        p.add_argument("--" + field, required=True)
    p.add_argument("--values", required=True, type=Path)
    p.add_argument("--approved-config")
    try:
        print(json.dumps(check(p.parse_args()), sort_keys=True))
    except Exception:
        raise SystemExit(
            "Cluster check failed. Inspect cluster access, namespace, deployment, zones, image and values in the authorized environment."
        ) from None
