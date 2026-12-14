# MedOps IQ payer validation program

**Release decision — synthetic and controlled engineering use only.** No health plan or regulator has approved clinical or commercial use. No customer, certificate, regulator response or pilot result is inferred from a test. The executive sponsor owns the go/no-go decision. Compliance can stop work and the assigned director can stop an individual study. No simulation, signature or dashboard automatically releases the product.

[Deployment and study setup](IQ-PAYER.md) · [Proposed six-week clinical pilot and draft inquiries](IQ-PILOT.md) · [Synthetic test results](iq-payer-validation.json)

## Release register

| # | Capability | Delivered here | Outstanding evidence or implementation |
|---|---|---|---|
| 1 | Clinical validation | Two blinded readers, adjudication, independent panel comparison and frozen payer baseline analysis | Contracted plan, independent clinicians, locked sampling protocol, real holdout and replication |
| 2 | Certification | Scoped signed evidence, expiry, withdrawal and named owners | Authorized legal signatory, application, agreement, official testing and decision |
| 3 | Measures | Offline event-count logic and signed expected-result comparison | Licensed specifications, full native year-specific logic and official decks |
| 4 | Reviewer access | Signed six-person roster, indexed subject filtering, read journal, roster and audit-chain checks before reads and updates | Validate assigned customer accounts and offboarding |
| 5 | Data origin | Independent signed source declaration, cohort digest and synthetic holds | Steward validates source truth and authority before signing |
| 6 | Scale | Indexed Kubernetes Job, authenticated worker results and disjoint key checks | Multi-node deployment, sustained workload and concurrency acceptance. Chart studies remain bounded at 1,000 |
| 7 | Medplum | Signed documentation requests, Task status and scheduled authorized Observation snapshots | Test dedicated restricted project, vendor connectivity and consent. No general chart sync in this app |
| 8 | Identity | OIDC audience, tenant, signed assurance claim, role checks and projected revocation policy | Validate IdP MFA policy, account recovery, SSO, key rotation and revocation |
| 9 | Security | Independent signing keys, access log, versioned events and state digests | Independent security assessment, privacy agreement, security monitoring and retention acceptance |
| 10 | Recovery | Three-zone scheduling, rollout verifier, disruption budget and isolated PostgreSQL restore comparison | Encrypted off-site backups, point-in-time recovery, zone failover and timed production drills |
| 11 | Population | Monthly summaries, adjacent-month member transitions and retained-cohort RAF and paid changes | Customer ETL, post-invoice corrections, stable crosswalk validation and managed distributed storage |
| 12 | Clinical AI | Offline chart candidate model holdout evaluation | Adjudicated source charts, subgroup drift and independent accuracy assessment |
| 13 | Risk | Optional pinned PY 2026 CMS-HCC V28 runner, segment and HCC variance | Additional vintages, authorized comparisons, coding and payment reconciliation |
| 14 | Quality | Coded-event recomputation, monthly rates, signed pre-invoice corrections and gap scenarios | Continuous provider event feeds, post-invoice restatement and calibrated prospective models |
| 15 | Collaboration | Provider-directed Medplum Task, signed refresh, document metadata, overdue queue and sign-off holds | Provider portal, notification, automatic status refresh and live content review |
| 16 | Digital twin | Ten Lab engines, intervention scenarios and observed-versus-projected closures | Prospective calibration and independent economic validation |
| 17 | Agent supervision | Deterministic next-review actions, eligibility controls, Lab agent evaluation | Live agent deployment, accountable escalation, outcome monitoring and independent review |
| 18 | Regulatory | Ordered reconciliation of signed handoff and response evidence | Authorized submitter, payload testing and live channel. This service does not transmit filings |
| 19 | Commercial | Contract expiry, signed PMPM rate, separate statement approval, duplicate prevention, signed payments, credits, refunds and independent one-to-one bank matching | Subscription lifecycle, processor integration, automated collections and batched processor-to-bank reconciliation |
| 20 | UX | Filtered plan dashboards, metric selection, Lab, revocable evidence verification and read-only native companion | Physical device, accessibility and payer usability evaluation, distribution and saved dashboard layouts |

## Governance and operating schedule

1. **Before intake**, the sponsor documents permitted use, plan, year, target, source, release digest, data retention and a named six-person roster. The statistician pre-registers sampling and subgroup tests. The plan steward and independent review authority use separate keys. Retain credential verification and conflict declarations outside the application. Archive old v1 records under the previous build. They have no approved v2 roster and cannot be continued by assigning the first viewer. Re-enroll under a new signed protocol.
2. **Before reading**, compliance records the protocol, permitted use, licensing, security and recovery milestones. Each must be current and verified. Missing, withdrawn or expired prerequisites close the reading queue and block new clinical decisions. The director independently approves the protocol. Keep source charts and the crosswalk with the plan.
3. **Weekly**, the clinical director checks blinded work completion, uncertainty and exceptions. Two named readers assess each chart. An independent adjudicator resolves disagreements. The statistician separately audits an agreement sample, bias, weights, clusters and generalizability. The [pilot design](IQ-PILOT.md) defines the proposed engineering thresholds. Any unresolved outcome or threshold failure holds the study. No retrospective relabeling to force acceptance.
4. **At study close**, the director accepts an eligible decision or stops the study. Compliance archives the signed results, independent qualification and scoped evidence. Record clinical review using the hash of the metrics object in the downloaded report. Every incident, model, year, definition, build, cohort or reviewer change requires controlled reassessment. A new intake is required to change the signed scope.
5. **Monthly and before each release**, the certification lead checks licenses, application, official tests, applicable award, plan audit and enrollment. Confirm external status with the issuer and independently check covered versions. The internal register cannot establish accreditation. Review expirations and withdrawals, suspend invalid use, keep rejection evidence and carry unresolved items to a new review. Run recovery and access drills quarterly and before production. Require documented acceptance from plan leadership, clinical director, security, compliance and operations before commercial use.

For NCQA software scope, use the [Measure Certification program](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/measure-certification/). Request the current application through My NCQA under Ask a Question → PCS → Measure Certification. Track the plan's [HEDIS Compliance Audit](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/hedis-compliance-audit-certification/) separately. Obtain written guidance for retrospective analysis of third-party classifications before using restricted content. The suggested first scope remains Medicare Advantage diabetic eye exams, subject to sponsor and licensing agreement.

## Evidence interfaces

Use the canonical JSON SHA-256 function in cms_v28.digest. Sign original UTF-8 JSON bytes with Ed25519 and upload an envelope containing base64 payload and signature. Sign in an independent controlled environment. Never put signing keys in an application pod. Dates are UTC with an exclusive expiry unless explicitly marked otherwise.

| Payload | Signer | Required contents |
|---|---|---|
| iq-source-v1 | Data steward | kind, tenant, cohort digest, classification (synthetic or retrospective), source reference, permitted_use set to validation, issued, expires within 90 days |
| payer-study-intake-v2 | Review authority | Generate using payer_protocol.py. The original cohort, data declaration, roster and image must match |
| iq-program-v1 | Review authority | kind, study ID, tenant, image, stage, positive increasing sequence, result (verified, withdrawn or failed), distinct artifact SHA-256, issued and expires within 366 days |
| iq-task-v1 | Data steward | kind, tenant, study ID, source digest from scope, project, director subject, member key, patient and provider FHIR IDs, authorization reference, purpose set to documentation, issued, expires within 14 days |
| iq-external-receipt-v1 | Independent receipt authority | kind, tenant, study ID, file and evidence SHA-256, day, stage and result. Start with Handoff and Sent. Follow the ordered stages in regulatory.receipt_stage |
| iq-month-v1 | Data steward | Exact aggregate output from payer_population.py after review |
| iq-pmpm-v1 | Review authority | kind, tenant, plan, currency USD, integer unit_cents, start and exclusive end on month boundaries |

The register lists the exact stage names in payer_program.py. A signature attests to the signer's review, not an automated check of authenticity with the issuing organization. Preserve all original documents and evidence envelopes in the controlled repository. A SHA-256 digest is not proof of ownership.

Optional chart values exchangeSecret and receiptSecret are off by default. The former supplies IQ_MEDPLUM_ORIGIN, IQ_MEDPLUM_PROJECT, IQ_MEDPLUM_CLIENT and IQ_MEDPLUM_SECRET. Grant only project-specific patient and organization reads plus Task create, search and read. Use restricted egress and review any vendor telemetry before connection. The latter supplies IQ_RECEIPT_KEY, a separate raw public key in base64. Re-present an approved task permit to check status. Task completion cannot change a diagnosis, close a gap or accept a study. If connectivity fails, reconcile existing task identifiers before retry. Stop future work and separately revoke remote access on withdrawal.

## Analytics and independent validation

Use payer_prepare.py INPUT OUTPUT with events.json matching the document field of rq_import in web/review-examples.json. Use a new protected output directory. For PY 2026 add --cms with the independently obtained pinned archive and people.json matching cms_v28.run. For independent extraction tests provide charts.json with records, library and model in the iq_validation.evaluate format. Include Quality.json, Risk.json or Integrity.json only for authorized independent reference comparisons. Output includes sensitive detail. Keep it offline. A comparison mismatch stops packaging. Never derive the clinical reference from the prediction under test.

Use payer_population.py ROOT --workers 2 to compute one plan, month and measure from manifest.json. Include tenant, plan, month (YYYY-MM), measure, version, classification and parts mapping local Parquet filenames to SHA-256 digests. Use disjoint sorted nonnegative member IDs and the signed integer columns in payer_population.FIELDS in order. Each row represents one enrolled member in that month. The three flags are 0 or 1, RAF inputs are in ten-thousandths and monetary values are cents. Exclusions take precedence. Upload only the reviewed signed aggregate. Each plan and month is billed once across measures. Compliance approves closed retrospective months only. The statement is an internal accounting record. No payment is collected.

Run python payer_audit.py against an isolated restored DATABASE_URL. Compare the resulting table digests with separately protected checkpoints. Do not restore login sessions. The old v1 data format needs separate reconciliation before cutover. The audit snapshot includes report decisions and settlement events. Read events are sensitive. Apply retention and restrict audit access. For a rehearsal use checks/payer_postgres.py with disposable local PostgreSQL and pg_dump and pg_restore on PATH.

## Interpretation of the engineering results

The [recorded comparison](iq-payer-validation.json) uses the same seed and synthetic enterprise population for both scenarios. The baseline missed the preventable-denial threshold at 5.61%. The eligibility screening preset passed at 2.24%, assuming 60% correction of flagged issues and 100% eligibility signal coverage. This is a scenario comparison. Real chart review, denial rates, unit economics and causal effects have not been established.

The second run passed the Lab's 19 checks under its own thresholds. It models 10,000 virtual users. The three separate loopback trials measure the shared analytics stack with a 5,000-client dashboard burst and a 50-client prediction test. The worst dashboard p95 was 1,751.3 ms, within the Lab's 2,000 ms threshold but above the proposed 250 ms API objective. The standalone payer application still needs a production-equivalent concurrent workload. The monthly aggregation test is separate and processed 10 million synthetic members in 40 partitions. It does not imply 10 million charts can be adjudicated interactively.

The new provider Task path passed a controlled FHIR transport fixture. Medplum server startup for the live rehearsal was blocked on outbound telemetry review. Approve the egress policy and verify telemetry disposition before running the server fixture. The browser and PostgreSQL rehearsals use isolated synthetic data and test credentials. Neither provides external clinical validation.

## December 13, 2026 recheck

The [recheck results](iq-payer-recheck.json) preserve the baseline failure, initial screening trial and separate repeat measurements. The synthetic baseline had 5.61% preventable denials against a 3% maximum. The eligibility-screening scenario modeled 2.24%. Its initial worst 5,000-client dashboard p95 reached 2,129.98 ms. After adding HTTP compression, the three repeat dashboard p95 values were 1,856.21, 1,726.76 and 1,839.73 ms. Applying those observations to the same screening scenario passes 19 of 19 Lab checks. The proposed 250 ms objective remains open. Run-to-run variation prevents attributing the full difference to compression.

The standalone study route had local p95 values of 17.79, 90.40 and 167.72 ms at 1, 16 and 32 workers respectively. A four-process indexed run matched the existing aggregate for all ten million synthetic members across 40 shards. The PostgreSQL rehearsal checked concurrent readings, signed settlement replay and balance limits, statement tampering, withdrawal and a ten-table restore. Chromium exercised all ten Lab engines, blinded readings, online verification and stop behavior. Both mobile variants exported iOS and Android JavaScript bundles. No cluster rollout, physical device acceptance, live payer transaction or certification is implied.

**P0 release blockers** include the clinical sponsor and independent validation, licensed measures, live channel authorization and testing, production identity and privacy controls, recovery drills, and signed release evidence. **P1 follow-up** includes processor reconciliation, provider follow-up, feed corrections, additional model vintages, multi-node load validation, device testing and accessible dashboard customization. The table above remains the controlling register.

## Follow-up production rehearsal

The next isolated PostgreSQL rehearsal checked account revocation, late corrections, stale approvals, bank matching and two separate 300-record synthetic panels. Comparison failed after withdrawal of the second study. The restore comparison covered twelve tables. The hardened Helm templates passed schema validation. No claims about production failover, real identities, bank connectivity or independent clinical outcomes follow from these tests.

Before deployment, use the [updated operator instructions](IQ-PAYER.md). The hardened profile and bank matching require separate configuration. The clinical director owns unresolved provider requests. The compliance lead owns replication review and finance exceptions.
