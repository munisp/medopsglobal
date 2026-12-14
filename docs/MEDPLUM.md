# MedOps exchange with Medplum

This is a supervised R4 bridge for claims investigations. Medplum is the FHIR server. MedOps owns review, record selection, resource mapping, deduplication, delivery, case projection and reconciliation. No Onyx or HAPI component is required. Use one approved route and one dedicated target project per deployment and tenant. The capability is disabled by default.

## Workflow

1. In Connections → Medplum exchange, an operator enters the source Patient and ExplanationOfBenefit IDs, an authorization reference and expiration, the analyst-reviewed disputed amount, reason, owner and filing deadline. Include up to 28 related resources by Type/id. Verify the actual authorization outside MedOps. The reference is an attestation, not automated consent verification.
2. A different reviewer verifies the request and approves the import. The worker checks the route, subscription, project, FHIR metadata, patient linkage and resource status. It writes a transaction Bundle, verifies the resulting resources and creates a single Investigate case with no payment. The source remains authoritative. No clinical decisions are inferred.
3. In Imported, the worker refreshes the approved selection every 900 seconds by default. Review changes in Medplum using the target IDs and versions on the transfer. The amount is supplied by the analyst and does not change on refresh.
4. For an approved documentation, authorization evidence or remittance review, the approving reviewer must explicitly authorize an EHR Task. MedOps rechecks the Patient and EOB fingerprints. A changed snapshot blocks release. The only external write is a conditional Task create. No clinical overwrite, claim filing or money movement is performed by this bridge.
5. During Waiting, the worker polls the Task every minute and mirrors the Task and status to Medplum and the case. This replaces the selection refresh. Completion ends polling and leaves the case open. Rejection, cancellation, failure or entry in error needs manual reconciliation. Sync now permits an additional read on a completed task.
6. Stop future sync revokes a job. This does not undo committed transfers, cancel an in-flight HTTP operation or retract a Task. Reconcile those at the destination. Reconcile existing jobs before rotating the pinned route. A transfer is unique by tenant, route and EOB. Reauthorizing a revoked transfer or migrating it to a new route requires operator-led reconciliation and is not automated.

## Set up the route

Use a dedicated [Medplum deployment](https://www.medplum.com/docs/self-hosting) and a non-admin ClientApplication with a scoped [AccessPolicy](https://www.medplum.com/docs/access/access-policies). Restrict membership to the intended project. Grant target read, identifier search, create, update and transaction access only for the selected resource types. Block other writers to the mirror. Enable appropriate audit, retention, encryption, backups, identity controls and private egress before introducing health information.

Copy [route.example.json](../deploy/medplum/route.example.json) outside source control. Set tenant, stable route name, UTC expiry, target project ID, registered client IDs, HTTPS R4 roots and token endpoints. For a Medplum source, also set source.project to enforce its project ID and admin check. For another EHR, scope the registration to that tenant. The worker uses OAuth client credentials. For SMART backend services, set source.kid and source.scope and mount the corresponding RSA private key. Register the public key with the source first.

Start read-only. Grant source read only for authorized types. For write-back include Task in types, grant Task read, search and conditional create, verify If-None-Exist behavior in the vendor sandbox, then set writeback true and repin the route before requesting new transfers. The client checks advertised interactions but cannot establish a vendor's atomic conditional behavior from metadata alone.

Create a ConfigMap with key route.json. Use a managed secret containing MEDOPS_TARGET_SECRET and either MEDOPS_SOURCE_SECRET or a separate SMART Secret with key key.pem. No secrets belong in the route. Pin the reviewed JSON using the repository's canonical digest.

```sh
python -c 'import json; from cms_v28 import digest; print(digest(json.load(open("route.json"))))'
```

Configure the existing Helm deployment with these additional values. Replace the sample digest with the output above.

```yaml
medplum:
  enabled: true
  configMap: approved-route
  configDigest: "<64 lowercase hex characters>"
  clientSecret: exchange-oauth
  smartKeySecret: ""  # Secret name for SMART instead of source secret
```

Rebuild the MedOps image from this revision. The API and worker mount the route and receive MEDOPS_INTEROP_CONFIG and MEDOPS_INTEROP_DIGEST. Only the interop worker gets the exchange secrets. It runs python main.py interop and requires DATABASE_URL and OIDC_ISSUER. The SMART key path is MEDOPS_EHR_PRIVATE_KEY. Restrict egress to the approved hosts. The Helm chart deploys the connector, not the Medplum server. Use the existing Revenue entitlement and admin role plus interop_operator or interop_reviewer under the medops-global OIDC client. Use separate accounts. Isolated demo mode has no live worker.

## Resource and operational limits

- Linked resources include Coverage, Observation, Condition, Procedure, Appointment, Encounter, Claim, MedicationRequest, ServiceRequest, DiagnosticReport and final or amended DocumentReference metadata. Task is reserved for return traffic. Use relative patient references. No automatic patient matching, bulk chart extraction, deletions, arbitrary writes or attachment downloads.
- Original top-level identifiers are replaced with a namespaced source digest. Selected references are rewritten to target IDs. Other references become opaque identifiers. Narrative is removed and security labels are retained. Source hashes, target IDs and versions are recorded. Treat both stores, logs and backups as sensitive. This is not de-identification.
- GET /interoperability?page=0 returns up to 100 jobs. POST actions are request, approve, send, refresh, retry and revoke. Updates require id and rev. Stale revisions return 409. The fhir_jobs table stores current state and leases. The fhir_audit table records revision, actor, time, phase and fingerprint. Restrict database access and export audit records to protected storage.
- The worker rechecks grants before writes, uses If-Match on updates and reconciles identifiers after uncertain delivery. It retries transient errors up to five attempts. Check Held jobs for access, contract, identifier or version conflicts before retry. Stop the worker and revoke access for unexpected routing. Monitor job age, expired grants, Held and Exception counts and worker restarts. There is no distributed transaction across the EHR, Medplum and MedOps.
- Before production, validate the actual vendor profiles, consent, scopes, restricted client policy, duplicate protection, revoked grants, concurrency, downtime recovery and retention. Rehearse recovery with synthetic records. Obtain privacy and operational approval for each route.

## Repeatable checks

Run python -m unittest test_medplum, python browser_check.py and python chart_check.py with the repository dependencies. With Docker, curl, OpenSSL and a built MedOps workspace run make test-medplum. The disposable fixture uses loopback ports 18501, 18502 and 15471, random bootstrap credentials, two pinned Medplum 5.2.19 instances and a separate PostgreSQL journal. It deletes its containers and volumes at exit. Bootstrap accounts are only for the isolated synthetic test.

The round trip checks four imports, zero replay writes, one changed Observation, rewritten patient linkage, a single Task across repeated delivery, completed status, a stale EOB block and one unpaid investigation. The source is a second Medplum server and the workflow uses injected test identities. This does not establish vendor certification, production throughput or live OIDC policy enforcement.
