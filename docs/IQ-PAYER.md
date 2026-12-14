# MedOps IQ for payers

Read the [validation program and 20-item release register](IQ-RELEASE.md) before taking in a payer cohort.

This service supports a health plan's retrospective validation of existing quality classifications and risk review flags. Run it independently of the MedOps Global provider service. It shares the repository, image and some validation code. It has a separate entry point, database, OIDC audience, cookie, tenant contract and Kubernetes chart. There is no dependency on a provider subscription, provider API, Stripe, claims worker or clearinghouse. The original suite's billing and workspaces are unchanged. Contract dates are provisioned manually. No customer has been onboarded by this change.

See the [clinical pilot and certification packet](IQ-PILOT.md) for the proposed first buyer, study design and draft inquiries.

## Try the training workspace

Install the repository requirements and run `python payer_iq.py` from the repository root in a development environment. Open http://127.0.0.1:8120 and load the training cohort. Switch to Clinical director to approve its protocol. Use each reviewer role to enter the 12 readings, then adjudicate disagreements. Download the aggregate results as the director. Training uses synthetic data and temporary SQLite. It cannot approve a release. Never put real identifiers in the training fields.

## Deploy a dedicated service

Build the existing Dockerfile and pin the image digest. Use a distinct namespace and PostgreSQL database for each payer. Do not reuse a provider database, identity client or credentials. The chart runs Gunicorn with `payer_iq:create_app()`. Expose the internal service only behind the organization's approved TLS ingress. Restrict ingress and egress, protect the database and backups, test restoration, export protected audit events and agree on deletion schedules before any protected data is introduced.

Create an OIDC client called `medops-iq` with redirect URL `PUBLIC_URL/callback`, a matching audience and a tenant claim. Use the Keycloak issuer with its realm signing keys. Assign exactly one of the following client roles per person. A subject is pinned to the first role used in a tenant. The intake signer must bind all six roles to distinct OIDC subjects before any member queue can open. Ensure unique named accounts and manage loss of access through a controlled restart of the study. Account identity alone cannot verify clinical qualifications.

| Role | Responsibility |
|---|---|
| sponsor | Upload authorized cohort, monitor study, download aggregate results |
| director | Approve protocol, stop work and record clinical acceptance |
| reader1 and reader2 | Independently abstract evidence in the approved chart system |
| adjudicator | Independently resolve discordant records |
| compliance | Attach externally reviewed, internally signed evidence |

Provision a dedicated Secret with DATABASE_URL, COOKIE_KEY (at least 32 random characters), OIDC_SECRET, OIDC_ISSUER, PUBLIC_URL, IQ_MFA_ACR (the exact IdP assurance level that requires MFA), IQ_STEWARD_KEY (the independent source steward public key) and MEDOPS_IQ_AUTHORITY (base64 raw Ed25519 public key). Keep signing keys outside MedOps. Use an authority controlled by the independent review function. Set contractEnd to the last authorized UTC date. A changed image invalidates intake authorization, so reconcile and close active studies before upgrading. Expiration blocks new review activity. It does not purge retained data.

```sh
helm template iq deploy/iq-payer --set-string "tenant=$TENANT,contractEnd=$END,runtimeSecret=$SECRET_NAME,image=$IMAGE"
helm upgrade --install iq deploy/iq-payer --namespace "$NAMESPACE" --set-string "tenant=$TENANT,contractEnd=$END,runtimeSecret=$SECRET_NAME,image=$IMAGE"
```

The browser and API share GET and POST /studies. GET pages are zero-based, ten studies per page. Updates require the latest study ID and revision. A conflict returns 409. Refresh and review the saved state before retry. The study and audit event commit together in PostgreSQL. The event hash links to its predecessor. Database administrators can change database content, so independently retain and reconcile protected audit copies. Provider tasks require additional configuration and signed authorization. There is no automatic regulatory filing.

## Authorization and data contract

Use the plan_load structure in [review examples](../web/review-examples.json). The synthetic example is only for development. Use a unique pseudonymous member key per person and a protected crosswalk kept outside IQ. Plan period must be a four-digit year. Use an opaque ID for the version, target and protocol. The existing loader limits the plan to 1,000 members and 600,000 JSON characters. The study persists the selected prediction per key, scope, review decisions, reference tokens and hashes. The original cohort stays with the plan. No raw chart text belongs in reference fields.

Quality evaluates supplied Gap, Met and Excluded classifications for one target. It does not independently calculate a licensed measure. Risk evaluates a prior category in a cohort where everyone had that prior category. Its absence from current categories flags a review candidate. A flag does not establish a diagnosis, payment or coding decision. Both modes require positive and negative examples.

Prepare ROSTER as a JSON object mapping each of the six role names to its exact OIDC subject. PROVENANCE is a signed source envelope described in the [release register](IQ-RELEASE.md). Generate an unsigned intake manifest inside the approved environment. Set IMAGE to the exact deployed digest reference. EXPIRY is exclusive and must be within 90 days of issuance.

```sh
python payer_protocol.py "$TENANT" Quality "$TARGET" "$PROTOCOL" "$COHORT" "$ROSTER" "$PROVENANCE" "$EXPIRY" > intake.json
```

The external authority must check the protocol, permitted use, clinical roster, source provenance, applicable licensing and exact cohort before signing the original JSON bytes. For both intake and final evidence, package base64 bytes in payload and the base64 Ed25519 signature in signature. Upload the signed authorization, signed provenance, roster and unchanged cohort. For retrospective cases the compliance lead must register the five review prerequisites before the director can approve readings. The application checks the signed scope, including the product, target, plan, year, version, cohort, thresholds, tenant and image. An invalid signature or changed scope prevents enrollment. Signed intake authorizes only retrospective review.

## Evidence and withdrawal

The aggregate download contains counts, confusion matrix, failed checks, study scope and digests. Use its scope hash after director acceptance as the scope string in scope.json for [IQ evidence assembly](../iq_evidence.py). Use [the independent comparison tool](../iq_qualification.py) to create qualification.json. For Quality the actual file must be the original frozen plan packet and the independently controlled reference must include all three scenarios. Never generate reference outcomes from predictions for a real validation. Risk also requires the existing CMS parity comparison. Attach the required distinct PDFs and have the authority check their provenance and scope before signing the assembled payload. Internal signature verification does not authenticate an NCQA award or CMS endorsement.

Stop a study immediately if permission is withdrawn, source identities are incorrect or blinding is compromised. The stop action does not cancel external Tasks already sent. The stop action preserves history, removes reading queues and puts attached evidence on hold. Neither acceptance nor evidence upload triggers submissions or changes to patient data.

## Reproduction

- Run `python -m unittest test_payer_iq` and `python chart_check.py` with the repository test dependencies.
- Run `PYTHONPATH=. python checks/payer_browser.py` with Chromium and Playwright.
- Use a disposable loopback PostgreSQL server with a fixture user allowed to create databases. Set PGPORT and PGPASSWORD, then run `PYTHONPATH=. python checks/payer_postgres.py`. It creates and drops a uniquely named database. JWTs are signed locally and the signing-key lookup is stubbed. Real sign-in and customer controls require separate acceptance.

## Report verification and withdrawal

The sponsor, director or compliance lead can request a report on a currently accepted retrospective study. Held synthetic studies can issue training files. The server validates the assigned role, revision, authorization, source, required program evidence and audit chain on each request. Study listings omit the downloadable report. A valid report never grants production approval.

Use the study's file picker to verify an issued JSON document before relying on it. The API accepts POST /reports with operation set to issue or verify, study id and integer revision. For verification include the parsed file in document. A changed revision invalidates an earlier issuance. A stop or loss of required evidence blocks new downloads and online verification. Keep copies in controlled storage and use the organization's recall procedure for previously downloaded files. Verification requires the original issuance journal. Preserve that journal during restores.

## Medplum responses

For an existing completed documentation Task, the steward can sign a new iq-task-v1 grant with documents mapping up to ten DocumentReference IDs to exact version IDs. The assigned director refreshes the Task using that grant. The returned local references must match the full authorized set, patient and custodian organization. The service checks current, final or amended metadata, records fingerprints and versions, and displays a count. It does not retrieve attachment URLs or accept inline chart bytes. Review content in the approved Medplum project. A returned document cannot approve a clinical reading.

## Reconciliation

Supply settlementSecret in Helm with IQ_SETTLEMENT_KEY containing an independent base64 Ed25519 public key. The sponsor uploads a signed posting from the settlement authority after separate compliance approval. Use the envelope described in [the release register](IQ-RELEASE.md). Include exactly the following payload fields.

| Fields | Values |
|---|---|
| type, kind | iq-posting-v1 and payment, credit or refund |
| tenant, plan, month, currency | Same scope as the approved USD statement |
| invoice, event | Canonical statement SHA-256 shown in the UI and unique lowercase SHA-256 event identifier |
| seq, day | Increasing integer beginning at 1 and YYYY-MM-DD UTC posting date from issue through today |
| amount_cents, original | Positive integer cents and null, or the original payment event identifier for a refund |

Use the same payload for retries. The server rebuilds the statement from the signed cohort and rate, serializes updates per invoice, and checks the balance and refund capacity. This records evidence of settlement. Payment initiation, processor dispute handling, bank reconciliation and collections remain external.

## Native payer companion

Set EXPO_PUBLIC_MEDOPS_PRODUCT=iq at Expo build time with EXPO_PUBLIC_MEDOPS_ORIGIN, EXPO_PUBLIC_MEDOPS_ISSUER and EXPO_PUBLIC_MEDOPS_CLIENT_ID for the dedicated payer environment. Register the medopsiq callback scheme and require the medops-iq audience, payer tenant, assigned role and configured assurance level. GET /mobile/iq?page=0 returns up to ten assigned study summaries. The app uses read-only status and work counts. Stopped or suspended studies show only year, product and phase. Reviewers use the web app for chart decisions. No production signing or store distribution is implied by an Expo export.

## Population operations

For an immutable monthly input use batch.enabled in the payer chart, batch.manifest set to the canonical digest of manifest.json, batch.inputClaim mounted read-only and a distinct restricted shared batch.outputClaim with atomic rename. Set batch.workers between one and the smaller of 256 and the partition count. Supply batch.keySecret with IQ_BATCH_KEY containing a base64-encoded random key of at least 32 bytes per run. Only the batch pods receive that key. The last worker to see every authenticated part publishes the aggregate. Require Job success, verify the expected output and have the steward approve it separately. For a controlled retry use python payer_fleet.py INPUT OUTPUT WORKERS --finalize with IQ_TENANT, IQ_BATCH_MANIFEST and the original worker secret. Protect and expire scratch data containing surrogate ID bounds. Shared-key authentication assumes trusted workers.

Use python payer_trajectory.py BEFORE AFTER SCENARIO.json on adjacent immutable exports with the same plan, measure, version, classification, tenant and stable member key namespace. Supply integer reach_bps, success_bps, cost_cents and avoided_cents in the scenario. The comparison separates denominator loss and plan exits from closures. It reports aggregate transitions, retained member changes and forecast error. Do not infer intervention effects from this observational comparison.

Set IQ_LOCAL_LOAD=1 for the optional 1, 16 and 32 worker trials in checks/payer_postgres.py. Each runs 256 authenticated requests on a synthetic study using an isolated PostgreSQL cluster. They include test token generation and in-process routing. They exclude real identity infrastructure, network latency, production routing and zone failures.

## Deployment and access revocation

The multi-zone Helm profile is opt-in. Set hardened=true, replicas=3 or greater, and accessPolicySecret to a dedicated projected Secret with a policy.json key. Confirm three schedulable zones with standard zone labels and enough capacity for a surge replica. The disruption budget allows one voluntary disruption. These settings cover the application only. Use an independently managed highly available database and run failover and restore drills before customer use.

The identity team publishes the following JSON fields. Restrict writes to the policy publisher. Mount the volume directly to allow Kubernetes updates. A policy update takes effect on the next request after the volume refresh. Verify propagation on every replica.

| Field | Meaning |
|---|---|
| tenant | Exact payer tenant |
| issued, expires | UTC dates with exclusive expiry at most seven days after issue |
| blocked | Array of principal digests computed by payer_origin.principal from tenant and OIDC subject |
| valid_after | Map of principal digests to Unix seconds. Tokens must have a later integer iat |

Renew before expiry. Missing, invalid or expired policy fails readiness and blocks protected requests in hardened mode. Revoke sessions at the issuer as well. Verify the assurance claim, audience and subject mapping with the actual issuer. The default development chart omits this additional policy.

## Replication and documentation

The director sees documentation status, overdue flags and evidence review actions while a study is active. The initial due date is the earlier of grant expiry and two calendar days from the initial request. Status checks do not reset it. Requests must start during reading. Refresh an existing Task with a new signed permission when needed. The director may confirm a completed, linked document review only if no finding changes. Stop and enroll a new study if evidence changes a decision. A failed, cancelled or unresolved request cannot be silently waived. Notifications and external Task cancellation remain operator responsibilities.

Compliance can compare two accepted studies through Independent replication or POST /replication with id, revision and replica (the second study ID). Both require an active roster assignment for the requesting compliance lead. Use the same plan, protocol, study version, product, segment, year, target, thresholds, build and stable member key namespace. The clinical panels must be independent. The service checks both audit trails, active authorizations, review prerequisites, disjoint member keys, different cohort and source digests, and recomputed statistics. It reports differences in precision and recall lower bounds in basis points and lists pending evidence for each study. It records both successful reads. Independent reviewers must confirm patient linkage, sampling, reviewer independence and suitability of the study design. A comparison does not establish equivalence, certification or authority to submit.

## Corrections and bank reconciliation

Use the existing Ed25519 envelope. Submit through the plan analytics dashboard or POST /portfolio with plan, month, measure, action and packet. Do not include account numbers or patient information.

* For action correct, the sponsor uploads a steward-signed iq-correction-v1 object with kind, issued (UTC date), previous (displayed current report digest), reason (digest of the retained reason), and report (complete replacement iq-month-v1). Preserve classification, version and scope. The input digest must change. Cross-measure financial and membership totals must still agree. Corrections and statement approval share a transaction lock. Approval now requires fingerprint from the latest portfolio response. A stale approval is rejected. Issued statements are locked. Use the separate financial adjustments process after approval.
* For action bank, configure bankSecret with an independent IQ_BANK_KEY public key. Compliance uploads an iq-bank-v1 packet with kind, tenant, plan, month, invoice, event, reference, day, currency, net_cents and fee_cents. Use USD, the statement digest, original ledger event digest, a unique lowercase SHA-256 bank reference and the settlement date. The signed net plus nonnegative fee must equal the positive payment or negative refund. Credits are excluded. Matching is limited to one cash posting per bank entry. Replaying an identical entry is safe. Bundled deposits, live processor pulls and bank transfers require separate integration.

The dashboard supports exact plan, measure and month filters across pages and a metric selector. Approval history, bank matches and prior monthly payloads are covered by the recovery digest. Conduct database migrations and access checks on an isolated backup before rollout.
