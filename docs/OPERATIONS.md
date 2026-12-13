> Historical build record. Use [the current guide](RELEASE.md) for 0.3.0.

# medops-global | Release 0.2.0 operating guide

## Release decision

**Staging candidate. Do not onboard paying customers or upload identifiable health data yet.** This release includes application code and separate deployment assets. No remote repository, merchant account, public domain, cloud environment, service agreement, clinical relationship or other corporate authorization was created. The automation handles bounded administrative work. An accountable operator owns exceptions and release decisions.

## Practice pilot

Use illustrative monthly USD test prices of $10,000 Practice, $25,000 Group and $50,000 Enterprise. These are hypotheses, independent of claim recovery dollars. Connect one authorized tenant through FHIR_TENANT, FHIR_URL and FHIR_TOKEN. Fetch EOB reads a single ExplanationOfBenefit by validated ID and checks the returned ID. An analyst confirms the disputed amount and deadline. Review 835 reads CLP entries with the standard asterisk and tilde delimiters. It flags unmatched amounts and possible reversals without posting cash. Validate independently against the payer’s complete implementation guide.

The filing receipt is an operator record. No payer receives an appeal from this application. Production eligibility, clearinghouse transactions, automatic coding and full remittance posting remain unconnected. Require an independent approver, approved clinical oversight and contracting, privacy and data-location review before any real cases. Trial objective is fewer missed deadlines and higher net recovery per eligible claim. Compare with a matched historical cohort.

## Evidence from the build environment

- Compiled Go and Rust, ran 20 automated tests on SQLite and reran those cases on an isolated PostgreSQL 16 instance. Coverage includes tenant separation, role handling, duplicate receipts, incorrect amounts, failure and recovery, stale work and domain transitions. See test_app.py and test_services.py. Go routes to Python on localhost. Rust runs the product calculation. The UI uses JavaScript.
- Exercised the dashboard, a complete example workflow, agent inbox and disconnected billing page through Chromium, Gunicorn and the Go gateway. The browser used synthetic records with demo privileges.
- Ran a real Temporal development service and worker activity with a disposable Postgres instance. Confirmed the scheduled queue reached review. The production Temporal namespace, TLS and worker failover need acceptance.
- Used librdkafka's local mock broker for protocol-level publishing. Ran the synthetic Parquet, Delta Lake and DataFusion example. These checks do not validate managed Kafka, the production data lake or event delivery semantics across a cluster.
- Ran a small local Qwen2.5 0.5B Instruct model through llama.cpp using synthetic tasks. Weak or irrelevant answers triggered a deterministic fallback in final testing. The model weights are not included. This proves request routing and fallback only. No accuracy or win-rate lift has been established.
- Linted Helm, validated Temporal and CronJob manifests against Kubernetes 1.32 schemas, installed a release into a disposable API server backed by etcd and exercised the alternate schedule via server-side dry run. That control plane had no nodes. No production pods, ingress, DNS, persistent volumes or distributed services were provisioned. Docker image building and GitHub Actions still need execution on the destination runner.
- Stripe signatures were verified with local fixtures. Hosted Checkout, portal, external data exchanges and notifications used mock responses. No customer, provider, bid or payment was contacted or transmitted. No live credentials are included.

## One environment per company

Use distinct databases, Keycloak clients, application signing material, accounts, Kubernetes namespaces, storage policies, alert routes, event topics and backups. The slug medops-global is the namespace, application audience and Temporal queue. Do not point multiple products at one database. Only plain synthetic input belongs in the default desktop demo.

1. Unzip the package. Use the source folder for inspection or run git clone medops-global.bundle medops-global-work to preserve history. The main branch has no remote. The included Verify workflow builds and tests. The manual Release image workflow targets GHCR and the release environment. Configure repository permissions, environment protection, image retention and private cluster pull access first.
2. Reserve a public HTTPS hostname, a certificate in secret medops-global-tls and an isolated namespace medops-global. Configure an APISIX ingress controller in ingress-apisix or change the policy to match your actual labels. Provision DNS, a metrics server, capacity in separate failure domains, a private PostgreSQL service with backups and a Temporal namespace. The chart targets an existing cluster. It does not install these external dependencies.
3. Populate the variables listed in deploy/settings.example through a secret manager. Use secret medops-global-runtime. Keep credentials outside source control. Set PUBLIC_URL to the exact origin with no path and configure Keycloak callback at that origin plus /callback. The Keycloak client must support authorization code with PKCE, client authentication, audience medops-global, subject, expiry, a server-managed tenant string and client roles under resource_access. Reader can view and export, operator can edit and admin performs approvals and billing. Limit all three to trusted staff. Sign-out clears the application session. End identity-provider SSO separately when required.
4. Set a random COOKIE_KEY of at least 32 characters. Use an encrypted PostgreSQL connection with certificate verification. The program creates its initial schema at startup. Confirm DDL permissions in staging, then move migrations to change-controlled administration before scaling. Login tokens are stored server-side. Restrict, encrypt and expire database copies.
5. Run python preflight.py with the approved environment loaded. It validates basic presence and consistency without displaying values. The charts use deployed mode, which requires an authenticated database-backed environment and payment configuration. Never set demo mode on an externally reachable system.
6. Supply CONTEXT, HOST and IMAGE in the release environment. IMAGE must be the immutable registry reference ending in @sha256 and the digest. Run sh deploy/release.sh for local rendering and cluster dry run. Only an authorized release operator should run sh deploy/release.sh deploy. The command checks the selected context, performs an atomic Helm upgrade, waits for both deployments and checks /ready. The default chart uses Temporal. The alternate scheduler=cron is for chart-based installs without a worker, not the default release script.
7. Monitor the API, workflow history, billing exceptions, broker lag and data reconciliation. On failure pause ingress and background processing, preserve queued records and compare committed receipt IDs. Use helm history medops-global -n medops-global and helm rollback medops-global REVISION -n medops-global --wait after confirming schema compatibility. Restore a separate database copy for investigation. Never replay a charge from a UI screenshot or roll back a ledger independently of processor reconciliation.

## Payment controls

Start with distinct test prices and one Stripe account per company. The current pricing is illustrative. Configure recurring USD prices exactly as in billing.PLANS. Set the matching PRICE variables. Use the 2025-06-30.basil API shape for the webhook destination. Register POST /events/stripe for checkout.session.completed, checkout.session.expired, invoice.paid, invoice.payment_failed and customer.subscription.deleted. Restrict the billing portal to payment method updates and cancellation for the trial. Disable automatic plan changes, discounts, credits and prorations in this test configuration.

The checkout redirect does not grant access. Verified invoice events must match the expected price and full amount. Duplicate events and invoices are ignored. Active access ends at the paid-through timestamp, with administrative billing controls remaining available. /finance provides the most recent 500 records and operational exceptions. It is not a general ledger or a bank reconciliation. The organization-level gate covers writes, not previously stored data or tier-specific feature quotas.

Before live use verify tax treatment, refund and chargeback handling, entitlement recovery after cancellation, pricing disclosure, dual reconciliation, dispute escalation, authorization and bank settlement. Current unsupported invoice shapes need manual resolution. A failed checkout or pending cancellation must be reviewed. The live environment requires BILLING_MODE=live and ENABLE_LIVE_BILLING=yes as well as the matching processor configuration. No switch has been enabled here. Stripe references are https://docs.stripe.com/billing/subscriptions/webhooks and https://docs.stripe.com/webhooks .

## Agent and integration operations

Temporal runs a periodic sweep. It refreshes status, enqueues deduplicated work, supersedes stale drafts and processes five jobs per cycle. A 90-second lease protects processing. Four failed attempts move work to the failed queue for explicit retry. Monitor throughput and oldest task age. Acknowledgement records review only. It cannot file, pay or send a message. The worker starts one named workflow per Temporal namespace. A timed-out activity can fail the workflow. Alert on termination and inspect history before restarting.

Without MODEL_URL the system uses domain rules. For a private inference server use MODEL_PROTOCOL=chat with a compatible /v1/chat/completions endpoint or ollama for /api/chat. Supply the base origin only and select an approved MODEL_NAME. MODEL_KEY is optional. Keep inference isolated and approve all data flows first. Text checks can miss incorrect guidance or reject good suggestions. Compare against expert-labeled cases and collect override rates before any expansion.

OPS_WEBHOOK is an optional internal HTTPS event receiver. Each event contains application, event ID, action and time only. Check X-Signature as HMAC-SHA256 of X-Time, a dot and the exact body, reject stale requests and deduplicate on Idempotency-Key. Unsent signals with six attempts require intervention. No external outreach is configured.

| Component | Delivery and boundary |
|---|---|
| Kafka and Dapr | Transactional outbox in events. Configure KAFKA and KAFKA_OPTIONS for authenticated brokers. Use only one publisher. With dapr=true provide a secured component called bus scoped to medops-global-worker. Deduplicate by event ID. Use the direct Kafka path with CronJob. |
| Redis, OpenSearch, Fluvio | Optional latest-event cache, event indexing and stream forwarding. Set REDIS_URL and OPENSEARCH with SEARCH_AUTH where needed. Fluvio needs an installed, configured CLI and topic. No external cluster was provisioned. |
| Mojaloop and TigerBeetle | Local simulator adapters only in integrations.py. They are separate from Stripe, use no production scheme and cannot establish bank settlement. Select a licensed partner, validate double-entry accounting and reconcile all reversals before connecting a money movement service. |
| APISIX, open-appsec | Chart targets an existing APISIX controller. The open-appsec attachment, policy and tuning require installation with the actual controller version. Legacy examples in docs/legacy are inactive and unsuitable for production. |
| Wazuh, OpenCTI, Kubecost | Platform integrations remain external. Assign an operations team to install, scope access, validate alert routing and verify cost allocation by namespace. Do not forward personal data. |
| Lakehouse | Install optional.txt, run make lake. Bronze input becomes Parquet, silver Delta stores weighted-distance inputs and DataFusion produces gold aggregates. Distances are straight-line estimates. The job overwrites sample outputs. Use aggregate locations only. Run python lake/run.py lake/example.csv --ray with Ray installed. Spark plus Sedona dependencies are required by lake/sedona_job.py. Flink SQL requires the Kafka connector and checkpoint configuration. These additional engines are examples, not a continuously operated data platform. |

## Go-live acceptance

Keep public traffic off until all of the following have named owners and retained evidence.

- Verify identity onboarding, tenant boundaries, staff removal, portal behavior, retention, backup restoration, data protection, incident handling and support contacts. The versioned workspace is still one serialized row per tenant. Normalize high-volume records, add schema migrations and load-test concurrent writers before scaling.
- Verify an immutable image on real worker nodes, DNS, TLS, worker restart, database failover, throughput, alerting, recovery and rollback. Authentication, billing and integration failures must be visible to on-call staff. Monitor outstanding events, stalled jobs, failed workflows and payment exceptions.
- Complete a processor test checkout, paid renewal, failed collection, duplicate event, cancellation, refund and reconciliation with a synthetic customer. Obtain commercial approval and review any remaining manual exceptions. No paid launch or legal compliance is certified.
- Validate domain-specific partner permissions and human review paths. Autonomous execution of clinical, contractual, bid-submission or discretionary financial decisions is outside this release.
