"""Operator-managed local Helm packages. Offline render by default."""

import argparse, hashlib, json, re, subprocess as sp, tempfile
from pathlib import Path

NAMES = ("openappsec", "wazuh", "opencti", "kubecost")


def validate(config):
    if set(config) != set(NAMES):
        raise ValueError("Expected the four platform releases")
    for name, x in config.items():
        if not re.fullmatch("[a-z][a-z0-9-]{0,61}[a-z0-9]", x["namespace"]):
            raise ValueError("Invalid namespace")
        if (
            not isinstance(x["workloads"], list)
            or not x["workloads"]
            or not all(
                re.fullmatch(
                    "(deployment|daemonset|statefulset)/[a-z0-9][a-z0-9.-]*", w
                )
                for w in x["workloads"]
            )
        ):
            raise ValueError("Specify exact workloads")
        for key in ("chart", "values"):
            p = Path(x[key])
            if (
                not p.is_file()
                or hashlib.sha256(p.read_bytes()).hexdigest() != x[key + "_sha256"]
            ):
                raise ValueError(name + " " + key + " digest mismatch")
        if not x["chart"].endswith(".tgz"):
            raise ValueError("Use a packaged chart")


def run(config, context=None, apply=False):
    if apply and not context:
        raise ValueError("Explicit context required")
    validate(config)

    def command(*cmd):
        return sp.check_output(cmd, stderr=sp.DEVNULL, timeout=1100)

    if (
        context
        and command("kubectl", "config", "current-context").decode().strip() != context
    ):
        raise ValueError("Context mismatch")
    with tempfile.TemporaryDirectory() as tmp:
        for name in NAMES:
            x = config[name]
            opts = ["--namespace", x["namespace"], "-f", x["values"]]
            command("helm", "lint", x["chart"], *opts)
            rendered = command("helm", "template", name, x["chart"], *opts)
            if not rendered.strip():
                raise ValueError("No manifests")
            if context:
                path = Path(tmp) / name
                path.write_bytes(rendered)
                resources = (
                    command(
                        "kubectl",
                        "--context",
                        context,
                        "-n",
                        x["namespace"],
                        "apply",
                        "--dry-run=server",
                        "-o",
                        "name",
                        "-f",
                        str(path),
                    )
                    .decode()
                    .splitlines()
                )
                if not set(x["workloads"]) <= {
                    r.replace(".apps/", "/") for r in resources
                }:
                    raise ValueError(name + " workload mismatch")
            print(name, "package checks completed")
        if apply:
            validate(config)
            for name in NAMES:
                x = config[name]
                command(
                    "helm",
                    "upgrade",
                    "--install",
                    name,
                    x["chart"],
                    "--namespace",
                    x["namespace"],
                    "-f",
                    x["values"],
                    "--kube-context",
                    context,
                    "--atomic",
                    "--wait",
                    "--timeout",
                    "15m",
                )
                for w in x["workloads"]:
                    command(
                        "kubectl",
                        "--context",
                        context,
                        "-n",
                        x["namespace"],
                        "rollout",
                        "status",
                        w,
                        "--timeout=4m",
                    )
                print(name, "rollout complete")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("config")
    p.add_argument("--context")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    try:
        run(json.loads(Path(a.config).read_text()), a.context, a.apply)
    except sp.CalledProcessError as e:
        raise SystemExit(
            e.cmd[0] + " " + e.cmd[1] + " failed, inspect protected deployment logs"
        )
