# MedOps recovery intelligence and release acceptance

[Advisor preview with synthetic postings](Advisor.png) · [Portal and alert flows](EXPERIENCE.md) · [Platform release](LAUNCH.md)

The Revenue workspace provides Advisor through GET /decision-support. The server uses the signed-in tenant. Readers can review results. Operators and administrators can request a checklist with POST /evidence-plan. The log stores the actor, claim ID, revision, UTC day and structured decision. Apply customer audit retention to advice_log. Review the source case before acting. Predictions never issue payments, submit claims or decide care.

## Ten features and how to assess them

| Feature | Method | Pilot metric |
|---|---|---|
| 90-day payment likelihood | Shared neural network, binary outcome | Brier score and calibration by specialty |
| Expected recovery | Predicted recovery fraction capped by payment probability, applied to remaining cents | Dollar error by payer |
| Time to next receipt | Conditional prediction among paid cases within 90 days | Median and mean absolute day error |
| Amount anomalies | Median absolute deviation within payer and specialty, minimum ten cases | Confirmed exceptions per review |
| Duplicate candidates | Reference prefix and matching payer, amount, reason and deadline | Reviewer-confirmed duplicate fraction |
| Denial mix change | Two adjacent 30-day windows, at least 30 per window, ten percentage points and two standard errors | Review precision after payer mix changes |
| Assignment suggestions | Rebalance weighted workload, keep deadlines within three days fixed | Overdue work and load dispersion |
| Cash forecast | Rolling comparison of four methods with later holdout | Absolute error vs three-month mean |
| Evidence checklist | Rank a fixed set of checks with model votes or use reference order | Payer reviewer acceptance and omissions |
| Conversational reports | Insights converts controlled vocabulary into validated group, metric and scope | Exact match and abstention rates |

The dashboard limits review to the first 100 prioritized open claims and 20 possible moves. Amounts, duplicate screening and workload rules are transparent heuristics. Mix changes are exploratory. Review differences in volume, assignment qualifications, censoring and payer requirements. The report gallery and checklist do not establish clinical or regulatory accuracy.

## Inference

Leave MEDOPS_MODELS empty and the legacy MEDOPS_ANALYTICS_MODEL disabled to use local rules. For an isolated installation, provision approved local Ollama models qwen3:8b and llama3.2:3b, then set MEDOPS_MODELS=qwen,llama. Default base URL is http://127.0.0.1:11434. For separate internal servers use QWEN_URL and LLAMA_URL with HTTPS, optional *_API_KEY from managed secrets, *_MODEL and *_PROTOCOL set to ollama or openai. Pin the model artifacts in the serving environment and restrict egress to approved routes. An explicitly provisioned compatible endpoint can also use ergo_local and ERGO_LOCAL_MODEL. No weights ship in this repository.

For three-way voting add ergo to MEDOPS_MODELS, grant the API workload approved Bedrock Converse access to the US profile us.amazon.ergo-1.0 and its inference destinations, and set MEDOPS_BEDROCK_APPROVED=yes and AWS_REGION. Obtain data governance approval first. Only analytics vocabulary, enumerated prior choices or a reason, workflow stage and two flags are sent by these two routes. No record attachments, claim names or notes. Each provider gets one vote. Results require a strict majority of configured providers, including unavailable providers in the denominator. Invalid output and timeout trigger abstention. A single configured route has no independent corroboration.

Run PYTHONPATH=. python checks/model_eval.py from the approved network with the selected models. Each must pass 15 synthetic reporting questions. Record model versions, endpoint identity, reviewed checklist samples, latency, outage behavior and staff acceptance in the referenced evaluation. A passing syntax exercise alone is insufficient for release.

## Offline validation

Run in a protected analytics environment with an approved PyTorch CPU build (tested with 2.8.0). Keep every input and generated artifact outside Git. Use an isolated tenant and an immutable IMAGE digest. Example commands assume a protected directory in DATA and an approved cutoff in THROUGH.

```sh
python train_outcomes.py --tenant "$AUTOMATION_TENANT" --through "$THROUGH" --data "$DATA/cases.jsonl" "$DATA/outcomes.json"
sha256sum "$DATA/outcomes.json"
python prepare_advisor.py forecast "$DATA/months.json" "$DATA/backtest.json"
```

Use at least 500 distinct first observations with 90 days of complete follow-up. Each JSON line contains a pseudonymous case key in case, ISO snapshot and due dates, amount and paid in integer cents at snapshot, reason, state and specialty from recovery_models.py, recovered90_bps of outstanding balance (0–10000) and days_next (1–90 or null if zero). Deduplicate upstream, exclude unresolved labels and investigate reversals. The latest 20% by date form the test group. Earlier training observations must mature before that split. Each group requires 100 records and at least 20 positive and 20 negative outcomes. Use --synthetic instead of --data for a pipeline rehearsal. Fixture models cannot load in the API.

Three holdout errors must beat training baselines. Before granting approval, assess calibration, specialty and payer subgroups, reversals and the dollar error of the capped amount on an independent customer cohort. Mount outcomes.json under MEDOPS_AI_DIR, pin MEDOPS_OUTCOME_DIGEST to its SHA-256 and set MEDOPS_OUTCOME_APPROVED=yes after review. Refresh within 90 days. Disable approval on drift. Monthly input maps contiguous complete YYYY-MM periods to net recovered integer cents with explicit zero months. Supply 12–36 months. The dashboard uses contiguous months with recorded postings and deducts reversals. Backtest exits 2 when the selected method underperforms the baseline.

## Customer controls

Use one mounted approval directory per deployment tenant. Set IMAGE, AUTOMATION_TENANT and MEDOPS_AI_DIR. Run the following commands offline. Output files are unsigned drafts.

```sh
python prepare_advisor.py portal-directory "$DATA/roster.json" "$DATA/portal-draft.json"
python prepare_advisor.py residential "$DATA/geo.json" "$DATA/geo-draft.json"
python prepare_advisor.py launch-evidence "$MEDOPS_AI_DIR/evidence" "$DATA/release-draft.json"
```

Provision external identities in the customer identity provider with tenant, stable subject and exactly one MedOps client role from patient, provider or payer. Exclude workforce roles. Roster is an array of objects containing subject and role. The draft retains SHA-256 subject hashes. A valid directory and a separate unexpired claim grant are required for deployed access. Install a signed roster before upgrading existing portals. Validate each role with a synthetic case, a callback or review request, completion, expiry and revocation. Remove departed users at the identity provider and refresh the directory.

Residential analysis requires explicit authorization. Inside the customer boundary supply cohort (reviewed population fingerprint), sites (latitude and longitude pairs), threshold_km and points (unique pseudonymous key, latitude and longitude triples). Confirm membership upstream. The transformer suppresses one-degree cells below eleven people. Only aggregate cells and public service sites are mounted. The Risk administrator sees approximate distances from cell centers to the nearest site. Suppression can exclude rural members. Never infer individual travel time from this report.

An authorized reviewer verifies each draft, records distinct owner and reviewer identifiers, sets approved true and signs the exact UTF-8 bytes using Ed25519 outside the application. Put base64 payload and signature in a JSON envelope named portal-directory.json, residential.json or launch-evidence.json under MEDOPS_AI_DIR. MEDOPS_RELEASE_PUBLIC holds the base64 raw verification key. The signature binds the stated reviewers, tenant, image and dates for at most 90 days. Enforce two-person review in the signing service. Rotate on deployment or revocation.

## Mobile, delivery and Kubernetes

Use the mobile folder and com.medopsglobal.companion. Configure Expo project ownership, platform signing and EXPO_PUBLIC_MEDOPS_ORIGIN, EXPO_PUBLIC_MEDOPS_ISSUER and EXPO_PUBLIC_MEDOPS_CLIENT_ID. Provide GOOGLE_SERVICES_JSON through the Android build file setting. Run npm ci, npm run bundle and eas build --platform all --profile production with the authorized build account. Validate physical devices and store review materials before eas submit. Android submission defaults to an internal draft. Test permission denial, background lock, opt-in, expiry, removal and delivery on both systems. Match the APNs environment to signed entitlements.

Use the Temporal worker. Set MEDOPS_NATIVE_PUSH=enabled on worker and API with OIDC configured. Set APNS_TEAM, APNS_KEY_ID, APNS_TOPIC, APNS_ENVIRONMENT (sandbox or production), FCM_PROJECT and MEDOPS_VAPID_CONTACT for dispatch. Give the worker Google application default credentials for the approved Firebase project. Set MEDOPS_VAPID_PUBLIC on the API. Administrators enroll from the device for seven days. Only generic alerts are sent. Check actual delivery and retirement of invalid registrations. Monitor retries, remove stale subscriptions and restrict access to device records.

Helm accepts preprovisioned advisorClaim (read-only approval PVC), advisorSecret (API settings), pushSecret (worker files apple.p8 and web.pem), apiServiceAccount and workerServiceAccount. Configure cloud workload identity through the cluster provider. Keep signing keys off the API. Default integration settings are disabled. Confirm network, storage, TLS, key rotation and egress policy before enabling.

## Release decision

Run PYTHONPATH=. python checks/enterprise.py --claims 5000 --concurrency 32 --requests 1500 for a synthetic, local, read-only benchmark. Repeat on approved staging with realistic data volume, concurrent writes, PostgreSQL, events, failover and the agreed latency budget. Local results cannot qualify the release.

Under evidence/ supply one JSON report per gate named ios, android, webpush, apns, fcm, model_eval, forecast, geography, portal_uat and capacity with .json suffix. Include kind matching filename stem, tenant, image, environment (staging or production), ISO date within 90 days, passed true and reference to protected execution evidence. The reviewer must verify the underlying records. Include evaluated per provider with correct and cases for model_eval, holdout, mae and baseline for forecast, and errors, requests, concurrency, p95_ms and target_ms for capacity. Require zero errors over at least 1,000 requests and 20 clients. Use the signed inventory procedure above. Any edit requires fresh approval.

Run python readiness_ai.py and enable MEDOPS_FULL_EXPERIENCE=enabled on the release runner for python commission.py with the platform evidence directory. Require both checks in release automation. The optional experience check complements the existing payer, IQ and deployment gates. It does not provision accounts, execute live submissions or certify external acceptance.
