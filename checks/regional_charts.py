"""Exercise real Helm rendering with strict Kubernetes schemas."""

import subprocess, yaml
from kubernetes_validate import validate


def render(chart, values, deny=False):
    r = subprocess.run(
        ["helm", "template", "example", chart, "-f", "-"],
        input=yaml.safe_dump(values),
        capture_output=True,
        text=True,
    )
    if deny:
        assert r.returncode, chart
        return
    assert not r.returncode, r.stderr
    docs = [d for d in yaml.safe_load_all(r.stdout) if d]
    for d in docs:
        validate(d, "1.31.0", strict=True)
    return docs


iq = "deploy/iq-payer"
v = dict(
    hardened=True,
    replicas=3,
    image="example.invalid/api@sha256:" + "a" * 64,
    tenant="demo",
    contractEnd="2030-01-01",
    runtimeSecret="runtime",
    accessPolicySecret="policy",
    site="nyc3",
    peerSite="atl1",
)
for role, count in [("", 3), ("primary", 3), ("standby", 0)]:
    docs = render(iq, dict(v, regionalRole=role))
    spec = next(d for d in docs if d["kind"] == "Deployment")["spec"]
    assert spec["replicas"] == count
    assert len(spec["template"]["spec"]["topologySpreadConstraints"]) == (
        1 if role else 2
    )
    assert any(d["kind"] == "PodDisruptionBudget" for d in docs) == bool(count)
for bad in (
    dict(peerSite="nyc3"),
    dict(hardened=False),
    dict(feed=dict(enabled=True)),
    dict(replicas=1),
):
    render(iq, dict(v, regionalRole="standby", **bad), True)
m = dict(
    baseURL="https://fhir.example.invalid/",
    appURL="https://app.example.invalid/",
    binaryClaim="files",
    runtimeSecret="runtime",
)
assert len(render("deploy/medplum", m)) == 4
render("deploy/medplum", dict(m, baseURL="http://bad/"), True)
docs = render(
    "chart",
    dict(companyTenant="sales", prospectClaim="batch", prospectPublicKey="example"),
)
assert sum("MEDOPS_PROSPECT_FEED" in str(d) for d in docs) == 1
print("Regional, FHIR and sales manifests passed")
