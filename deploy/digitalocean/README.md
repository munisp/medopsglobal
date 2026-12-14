# DigitalOcean rehearsal and controlled release

Use synthetic records. This module provisions the two Kubernetes clusters, networks, and managed PostgreSQL topology for IQ. It does not deploy the complete application stack, bill customers, or provide a compliance determination.

## Provisioning

1. Create a dedicated team and separate environments. Verify [eligible services and BAA terms](https://www.digitalocean.com/trust/hipaa-at-do) and obtain written coverage for all services, backups and downstream support before PHI. Keep identifiers and sensitive values out of monitoring, build logs, Terraform inputs and DigitalOcean Insights. Use an encrypted, locked, access-controlled remote state backend before generating any real plan. State can contain database credentials and cluster access material. Keep secrets and plans out of git.
2. From this directory run `terraform init -backend=false -lockfile=readonly`, `terraform validate` and `terraform test` for credential-free mocked plans. For real provisioning configure the backend and reinitialize. Supply prefix, kubernetes_version supported in both sites, and operator_cidrs via private runner inputs. Verify regional availability, quota, storage, database trusted sources, CIDR overlap, cross-region replication and price. Default sites are NYC3 and ATL1. Have an operator review a saved plan in a protected runner before applying. Destroy protection requires a separate decommissioning review.
3. Bind authenticated contexts to each output cluster ID. Create namespaces, limited operator roles, network policies, certificate management, private registry access, per-site runtime and policy secrets as specified in [IQ payer](../../docs/IQ-PAYER.md). Validate database TLS peer identity and restrict the standby from writing. Do not reuse a default DBA credential. The active IQ API uses three distinct hosts within a site. A cold standby in another region has zero pods. This is different from the default chart's three-zone design and requires independent qualification. Jobs and feeds are excluded from this mode.
4. Supply a private JSON file matching this example. Verify expected region labels and kube-system namespace UIDs from trusted inventory. Use identical secret names with site-specific values.

```json
{
  "namespace":"iq-pilot","release":"iq",
  "primary":{"context":"iq-east","region":"nyc3","uid":"replace-primary"},
  "standby":{"context":"iq-south","region":"atl1","uid":"replace-standby"},
  "values":{"tenant":"pilot","contractEnd":"2027-12-31","hardened":true,"replicas":3,
    "runtimeSecret":"iq-runtime","accessPolicySecret":"iq-access","image":"replace-with-image-at-digest"}
}
```

5. For initial install only run `python pair.py /private/pair.json --install`. The command dry-runs both sites with the API servers, then installs standby first with per-site rollback on failure. Inspect both sites after interruption. It does not replace existing releases. Run without the flag every minute on a read-only monitor. Publish stdout via atomic textfile replacement to an internal Prometheus exporter, one job per pair. Load alerts.yaml and test notification routing. Include external probes for synthetic access, TLS, database lag, backup age, storage, clinical queues, audit delivery and operator access. The pair metric covers deployment counts, host distribution, readiness, image reference and selected pod controls. It cannot catch every access or data integrity issue.

## Medplum

Follow [exchange setup](../../docs/MEDPLUM.md). In a separate restricted namespace provide encrypted ReadWriteMany storage and same-namespace backends or TLS proxies labeled medplum-backend=postgres and medplum-backend=redis on 5432 and 6379. Supply keys specified in ../medplum/templates/server.yaml in a dedicated runtime Secret. Restrict access to bootstrap credentials, rotate after initialization and verify backups of both database and binary files. Enforce authenticated transport including internal hops. Verify CNI policy enforcement and that APISIX and DNS selectors match. Deny additional egress by default.

Render with `helm template fhir ../medplum --set baseURL=https://fhir.example.invalid/,appURL=https://app.example.invalid/,runtimeSecret=fhir-runtime,binaryClaim=fhir-files`. Substitute approved hosts. Validate with server-side dry run before installation. Configure APISIX TLS to the private service, provision projects and least-privilege clients, then run bidirectional synthetic exchange including revocation, retry, duplicate and conflict checks. The server chart does not ship the Medplum web app, provision clients or migrate external data.

## Controlled database promotion

Run from a single secured recovery runner. Mount read-only /etc/medops/recovery-policy.json with scope plus operations and security base64 raw Ed25519 public keys. Mount a durable, exclusive, shared POSIX journal at /var/lib/medops/promotions. Restrict doctl credentials to that runner. Ensure no alternate promotion path is active.

1. Freeze changes and ingress. Independently isolate all old writers, including workers, credentials and network routes. Confirm termination of existing sessions. Verify restore evidence and measure lag in seconds. If fencing cannot be proven, stop. The program checks signed attestations and does not perform the isolation or independently measure lag.
2. Prepare a plan with action equal to promote-postgres-v1, exact policy scope containing tenant, primary and recovery region names, database UUID, replica name in replica and replica UUID in replica_id. Include observed and expires as Unix seconds within five minutes, lag_seconds up to 300, writer_fenced_sha256 and restore_drill_sha256 referencing two distinct externally held reports. The five-minute bound is a proposed limit subject to customer approval.
3. Two independent operators inspect the evidence and sign the same canonical bytes using Python json.dumps(plan,sort_keys=True,separators=(",",":")).encode(). Wrap the plan in a JSON object with keys plan and signatures. Signatures contains operations and security encoded in base64. Run `python recovery.py /private/envelope.json` offline. Only a separately authorized invocation with --promote checks the live replica, journals an exclusive intent and calls doctl. A timeout is uncertain. Inspect provider status and journal before any remediation. Never delete the intent to retry.
4. Keep ingress closed. Check the promoted endpoint, firewall, TLS, write probe, reconciliation and restore position. Update secrets and reconcile Terraform state before any further apply. Under change control, activate the new site using the primary chart role only after the old site is fenced. Test access, synthetic workflows and metrics before routing traffic. Rebuild the standby from the new writer. Update the inventory and repeat a measured recovery drill. DNS, job resumption, failback and clinical release remain operator decisions.

Practice failure scenarios with a disposable pair and synthetic data. Record measured recovery time, data loss, denied duplicate promotion, rollback outcome and independent sign-off. A mocked pass cannot establish uptime or recovery objectives.
