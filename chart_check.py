import yaml, subprocess, kubernetes_validate as k

for scheduler in ["cron", "temporal"]:
    for profile in ([], ["--set", "outbox=true"], ["-f", "deploy/staging.yaml"]):
        result = subprocess.check_output(
            [
                "helm",
                "template",
                "medops-global",
                "chart",
                "--set",
                "scheduler=" + scheduler,
                *profile,
            ]
        )
        objects = [o for o in yaml.safe_load_all(result) if o]
        for o in objects:
            if o["kind"] not in ("Component", "ApisixTls", "ApisixRoute"):
                k.validate(o, "1.32.0", strict=True)
        if "-f" in profile:
            assert {"ApisixRoute", "ApisixTls", "Component"} <= {
                o["kind"] for o in objects
            }
            roles = {
                o["metadata"]["labels"]["role"]: o["spec"]["template"]["metadata"][
                    "annotations"
                ]["dapr.io/enabled"]
                for o in objects
                if o["kind"] == "Deployment"
            }
            assert set(roles) == {"outbox", "api", "consumer"} | (
                {"worker"} if scheduler == "temporal" else set()
            )
            assert [r for r in roles if roles[r] == "true"] == ["outbox"]
        print("PASS", scheduler, profile)
args = [
    "helm",
    "template",
    "medops-global",
    "chart",
    "-f",
    "deploy/production.yaml",
    "--set-string",
    "hostname=app.example.org,image=registry.example.org/medops@sha256:" + "a" * 64,
]
subprocess.run(args, stdout=subprocess.DEVNULL, check=True)
for bad in ("consumer=false", "dapr=false", "scheduler=cron", "apisixRoute=false"):
    assert subprocess.run(args + ["--set", bad], capture_output=True).returncode != 0
print("PASS production profile")

edition = args + ["--set", "ediSecret=edi-private"]
for field in (
    "ediSecret",
    "ediCatalogClaim",
    "ediAuthority",
    "iqAuthority",
    "sloAuthority",
    "sloReport",
):
    assert (
        subprocess.run(edition + ["--set", field + "="], capture_output=True).returncode
        != 0
    )
rendered = subprocess.check_output(
    edition
    + [
        "--set",
        "ediCatalogClaim=edi-codes,iqAuthority=iq-public,advisorSecret=advisor-config,advisorClaim=advisor-data,pushSecret=push-keys,apiServiceAccount=inference,workerServiceAccount=delivery,filingClaim=protected-filings,filingConfig=filing-public,medicationClaim=medications,medicationTenant=demo,medicationDigest=fixture",
    ]
)
seen = set()
for obj in yaml.safe_load_all(rendered):
    if not obj or obj["kind"] != "Deployment":
        continue
    k.validate(obj, "1.32.0", strict=True)
    role = obj["metadata"]["labels"]["role"]
    seen.add(role)
    container0 = obj["spec"]["template"]["spec"]["containers"][0]
    names = {x["name"] for x in container0["env"]}
    assert ("MEDOPS_AI_DIR" in names) == (role in ("api", "analytics"))
    assert ("APNS_KEY_FILE" in names) == (role == "worker")
    assert ("MEDOPS_FILING_ROOT" in names) == (role == "api")
    assert ("MEDOPS_RECEIPT_AUTHORITY" in names) == (role == "api")
    assert ("MEDOPS_MEDICATION_FILE" in names) == (role == "api")
    assert ("MEDOPS_IQ_AUTHORITY" in names) == (role in ("api", "analytics"))
    assert ("MEDOPS_SLO_AUTHORITY" in names) == (role in ("worker", "api"))
    assert ("MEDOPS_SLO_FILE" in names) == (role == "worker")
    pod = obj["spec"]["template"]["spec"]
    assert pod.get("serviceAccountName") == {
        "api": "inference",
        "worker": "delivery",
    }.get(role)
    assert ("APNS_KEY_FILE" in names) == (role == "worker")
    assert ("MEDOPS_AI_DIR" in names) == (role in ("api", "analytics"))
    container = pod["containers"][0]
    enabled = role in ("api", "worker")
    assert ({"secretRef": {"name": "edi-private"}} in container["envFrom"]) == enabled
    assert (
        any(
            v["name"] == "edi-codes" and v["readOnly"]
            for v in container["volumeMounts"]
        )
        == enabled
    )
assert seen == {"analytics", "api", "worker", "consumer", "outbox"}
print("PASS EDI isolation")

for pilot in ("stedi", "partner", "plan"):
    profile = [
        "helm",
        "template",
        "medops-global",
        "chart",
        "-f",
        f"deploy/pilots/{pilot}.yaml",
    ]
    assert subprocess.run(profile, capture_output=True).returncode != 0
    profile.extend(["--namespace", "medops-pilot-" + pilot])
    resources = list(yaml.safe_load_all(subprocess.check_output(profile)))
    roles = set()
    for obj in resources:
        if not obj or obj["kind"] != "Deployment":
            continue
        k.validate(obj, "1.32.0", strict=True)
        app = obj["spec"]["template"]["spec"]["containers"][0]
        roles.add(app["name"])
        env = {x["name"]: x.get("value") for x in app["env"]}
        assert (
            env["EDI_USAGE"] == "T"
            and env["EDI_ENABLED"] == "0"
            and env["PAYER_ENABLED"] == "no"
        )
        assert env["BILLING_MODE"] == "test" and env["EDI_PROVIDER"] == pilot
        assert ("Risk" in env["MEDOPS_PRODUCTS_ENTERPRISE"]) == (pilot == "plan")
    assert roles == {"api", "worker", "consumer", "outbox"}
    for setting in (
        "production=true",
        "ediSecret=live",
        "scheduler=cron",
        "filingClaim=live",
    ):
        assert (
            subprocess.run(profile + ["--set", setting], capture_output=True).returncode
            != 0
        )
    print("PASS isolated pilot", pilot)

for mode in ("lake", "prepare", "reference"):
    args = [
        "helm",
        "template",
        "medops-global",
        "chart",
        "--set",
        "populationJob.mode="
        + mode
        + ",populationJob.inputClaim=approved,populationJob.outputClaim=derived,populationJob.run=batch-1,populationJob.settingsSecret=public-settings,image=local/image@sha256:"
        + "b" * 64,
    ]
    job = next(
        x
        for x in yaml.safe_load_all(subprocess.check_output(args))
        if x and x["kind"] == "Job"
    )
    k.validate(job, "1.32.0", strict=True)
    c = job["spec"]["template"]["spec"]["containers"][0]
    assert c["volumeMounts"][0]["readOnly"] and c["args"][0] == mode
    assert ("envFrom" in c) == (mode != "lake")
print("PASS isolated population jobs")
docs = yaml.safe_load_all(
    subprocess.check_output(
        ["helm", "template", "medops-global", "chart"]
        + [
            "--set",
            "analyticsWorker=true,advisorSecret=analytical,advisorClaim=approved,iqAuthority=iq",
        ]
    )
)
pod = next(
    o["spec"]["template"]["spec"]
    for o in docs
    if o
    and o["kind"] == "Deployment"
    and o["metadata"]["labels"]["role"] == "analytics"
)
assert pod["containers"][0]["command"] == ["python", "main.py", "analytics"]
assert all(
    "analytical" != r["secretRef"]["name"] for r in pod["containers"][0]["envFrom"]
)
print("PASS analytics worker")

exchange = subprocess.check_output([
    "helm", "template", "medops-global", "chart", "--set",
    "medplum.enabled=true,medplum.configMap=route,medplum.clientSecret=oauth,"
    "medplum.smartKeySecret=smart,medplum.configDigest=" + "b" * 64
])
workers = {}
for obj in yaml.safe_load_all(exchange):
    if obj and obj["kind"] == "Deployment":
        k.validate(obj, "1.32.0", strict=True)
        pod = obj["spec"]["template"]["spec"]
        role = obj["metadata"]["labels"]["role"]
        workers[role] = pod
        assert ("oauth" in str(pod)) == (role == "interop")
        assert ("key.pem" in str(pod)) == (role == "interop")
        assert ("route.json" in str(pod)) == (role in ("interop", "api"))
assert workers["interop"]["containers"][0]["command"] == ["python", "main.py", "interop"]
print("PASS Medplum worker credential isolation")

payer = subprocess.check_output([
    "helm", "template", "iq-payer", "deploy/iq-payer", "--set-string",
    "tenant=test,contractEnd=2027-01-01,runtimeSecret=payer-runtime,exchangeSecret=iq-mp,receiptSecret=iq-receipt,image=example.invalid/iq@sha256:" + "a"*64
])
objects = list(yaml.safe_load_all(payer))
assert {o["kind"] for o in objects} == {"Deployment","Service"}
for o in objects:
    k.validate(o,"1.32.0",strict=True)
assert b"payer_iq:create_app()" in payer and b"STRIPE" not in payer and b"main:app" not in payer
print("PASS standalone payer service")

assert all(k in payer for k in (b"IQ_MEDPLUM_SECRET",b"IQ_STEWARD_KEY",b"IQ_MFA_ACR",b"IQ_RECEIPT_KEY"))

batch = subprocess.check_output([
    "helm", "template", "iq-payer", "deploy/iq-payer", "--set-string",
    "tenant=test,contractEnd=2027-01-01,runtimeSecret=payer-runtime,settlementSecret=posting-key,image=example.invalid/iq@sha256:" + "a"*64
    + ",batch.inputClaim=source,batch.outputClaim=results,batch.keySecret=worker-key,batch.manifest=" + "b"*64,
    "--set", "batch.enabled=true"
])
objects = list(yaml.safe_load_all(batch))
for obj in objects:
    k.validate(obj,"1.32.0",strict=True)
job = next(obj for obj in objects if obj["kind"]=="Job")
assert job["spec"]["completionMode"]=="Indexed"
assert "worker-key" in str(job) and "posting-key" not in str(job) and "payer-runtime" not in str(job)
assert "posting-key" in str(next(obj for obj in objects if obj["kind"]=="Deployment"))
print("PASS indexed payer workers and settlement key isolation")

hardened_args = ["helm","template","iq-payer","deploy/iq-payer","--set-string",
    "tenant=test,contractEnd=2027-01-01,runtimeSecret=payer-runtime,bankSecret=bank-key,image=example.invalid/iq@sha256:"+"c"*64,
    "--set","hardened=true,replicas=3"]
assert subprocess.run(hardened_args,capture_output=True).returncode != 0
objects = list(yaml.safe_load_all(subprocess.check_output(hardened_args+["--set-string","accessPolicySecret=access-policy"])))
assert {v["kind"] for v in objects} == {"Deployment","Service","PodDisruptionBudget"}
for obj in objects:
    k.validate(obj,"1.32.0",strict=True)
pod = next(obj for obj in objects if obj["kind"]=="Deployment")["spec"]["template"]["spec"]
assert pod["topologySpreadConstraints"][0]["minDomains"]==3 and "access-policy" in str(pod)
print("PASS hardened multi-zone payer policy and disruption budget")

feed_args=hardened_args+["--set-string","accessPolicySecret=policy,feed.sourceClaim=source,feed.stagingClaim=stage,feed.readerSecret=reader","--set","feed.enabled=true"]
objects=list(yaml.safe_load_all(subprocess.check_output(feed_args)))
cron=next(obj for obj in objects if obj["kind"]=="CronJob")
k.validate(cron,"1.32.0",strict=True)
assert cron["spec"]["concurrencyPolicy"]=="Forbid" and "reader" in str(cron)
assert all(v not in str(cron) for v in ("payer-runtime","DATABASE_URL","bank-key","COOKIE_KEY"))
assert subprocess.run(feed_args+["--set-string","feed.stagingClaim=source"],capture_output=True).returncode!=0
print("PASS isolated signed Medplum snapshot scheduler")

# Exercise post-rollout checks using the rendered hardened pod spec.
from checks.payer_cluster import zonemap,assess
import copy
deployment=next(o for o in objects if o["kind"]=="Deployment")
deployment["metadata"]["generation"]=2
deployment["status"]=dict(observedGeneration=2,availableReplicas=3,readyReplicas=3,updatedReplicas=3)
budget=next(o for o in objects if o["kind"]=="PodDisruptionBudget")
budget["status"]={"currentHealthy":3}
nodes=[dict(metadata=dict(name=str(i),labels={"topology.kubernetes.io/zone":str(i)}),spec={},status=dict(conditions=[dict(type="Ready",status="True")])) for i in range(3)]
zones=zonemap(nodes)
pods=[dict(metadata={},spec=dict(copy.deepcopy(deployment["spec"]["template"]["spec"]),nodeName=n),status=dict(phase="Running",conditions=[dict(type="Ready",status="True")])) for n in zones]
config=dict(tenant="test",contractEnd="2027-01-01",image="example.invalid/iq@sha256:"+"c"*64,replicas=3)
assert assess(config,deployment,pods,zones,budget)["ready"]==3
for case in ("stale","zone","image","unready"):
    bad=copy.deepcopy(pods)
    dep=copy.deepcopy(deployment)
    if case=="stale":dep["status"]["observedGeneration"]=1
    if case=="zone":bad[0]["spec"]["nodeName"]="1"
    if case=="image":bad[0]["spec"]["containers"][0]["image"]="other"
    if case=="unready":bad[0]["status"]["conditions"][0]["status"]="False"
    try:assess(config,dep,bad,zones,budget)
    except ValueError:pass
    else:raise AssertionError(case)
print("PASS rollout checks reject image drift, stale status, missing zone and unavailable replica")

# Use the real Helm renderer and only simulated Kubernetes responses.
import tempfile, json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from checks.payer_cluster import check as inspect_cluster
with tempfile.TemporaryDirectory() as sandbox:
    cfg = dict(config, hardened=True,runtimeSecret="payer-runtime",accessPolicySecret="policy",contractEnd="2099-01-01")
    file=Path(sandbox)/"values.yaml"
    file.write_text(yaml.safe_dump(cfg))
    args=SimpleNamespace(context="fixture",namespace="pilot",namespace_uid="pilot-uid",tenant="test",release="iq-payer",image=cfg["image"],values=file,mode="preflight")
    actual_run=subprocess.run
    def exercise(cmd,**kwargs):
        if cmd[:2]==["helm","template"]:return actual_run(cmd,**kwargs)
        assert cmd[0]=="kubectl" and "fixture" in cmd
        if "apply" in cmd:
            assert "--dry-run=server" in cmd
            return SimpleNamespace(stdout=b"")
        assert "get" in cmd
        response={"namespace":{"metadata":{"uid":"pilot-uid"}},"nodes":{"items":nodes}}[cmd[cmd.index("get")+1]]
        return SimpleNamespace(stdout=json.dumps(response).encode())
    with patch("subprocess.run",side_effect=exercise):
        proof=inspect_cluster(args)
        assert proof["stage"]=="server dry run" and not proof["production_approved"]
        args.mode="deploy"
        args.approved_config=proof["deployment_digest"]
        args.release="wrong-release"
        try:inspect_cluster(args)
        except ValueError:pass
        else:raise AssertionError("Changed rollout target")
print("PASS deployment binding with simulated Kubernetes API")
