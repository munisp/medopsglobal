# Revenue operations and competitive gaps

**Decision — hold commercial release.** Use synthetic records in the sandbox. External calls require approved infrastructure and authorized partners. No acceptance, certification, actual recovery, uptime guarantee or clinical efficacy is inferred from the [campaign](revenue-validation.json).

## Try it

In the existing local demo choose **Revenue operations → Analyze example**. Four encounters across two sites show a $65 variance and a $16 increase in allowed charges under a uniform 4% proposal. One review is assigned and one remains unassigned. Import the [example format](../web/revenue-example.json) to change those assumptions. The dashboard is a point-in-time analysis. It does not modify posted charges.

Choose **Simulation Lab → Eligibility screening**. Change proposed rate, appeal cost, staffing and coverage. Compare the original denial classifier with the separate shadow results under **Revenue workflow rehearsal**. Inspect the top recovery cases and export the run. The simulation never submits to partners.

## Implementation register

Each row identifies the implemented boundary and the next acceptance requirement. P0 and P1 numbers match the competitive assessment. All live routes are subject to the [production release process](PRODUCTION-EDI.md).

| Priority | Delivered and exercised | Remaining |
|---|---|---|
| P0 1 EHR | [R4 adapter](../revenue_fhir.py) reads appointments, coverage, patient references and final document metadata. Conditional reconciliation Task creation with read-back. Tested with mocked transport. | Vendor-specific authorization, scopes, mappings, sandbox validation, scheduling changes, bulk history and native financial posting. |
| P0 2 Clearinghouse | Existing [transaction evidence](PAYER-ACCEPTANCE.md), signed EDI permit rechecked for the new channel. | All 15 [pilot routes](pilot-routes.csv) still blocked. Trading partner and payer approvals required. |
| P0 3 Denials | [Temporal holdout and shared scoring](../denial_model.py), version pin, shadow API, abstention, drift reports. | External labeled claims, untouched practices, agreed costs, independent approval and automated champion promotion or rollback. |
| P0 4 Authorization | Eligibility, chart collection, independent review, decision, units and service date check before claim. | Partner connectivity including CRD, DTR and PAS, real renewals, shared visit accumulators and rescheduling. |
| P0 5 Policy | [Signed current and candidate snapshot comparison](../revenue_watch.py), future effective dates, withdrawal flags and review routing. | Agreements, automated source acquisition, natural-language policy extraction and reviewed publication. |
| P0 6 Repricing | Versioned contract CSV, ranked reductions, case, percent and unit methods, offsets and variance. | Complex carve-outs, PDF extraction, licensed schedules and independent reconciliation. |
| P0 7 Appeals | Reviewer release, evidence and contract references, disputed balance, deadline, stable submission key, pending status lookup, adjudication and recovery. | Partner-specific forms and transports, rejection remediation, appeal-specific deadlines and integration with independently verified bank settlement. |
| P0 8 Clinical | [Signed comparison](../revenue_assurance.py) includes unflagged charts, two distinct reviewers and third adjudication for disagreement. | Actual independent labels, representative sampling, production NLP and clinical acceptance. |
| P0 9 Data | Tenant, duplicate, patient linkage, chronology, effective-date and balance checks. Application transactions preserve versions, receipts and audit hashes. | Reconcile completeness with each source system and independent treasury records. |
| P0 10 Operations | Existing [analytics qualification](ANALYTICS-QUALIFICATION.md), signed route, identities, replay protection, measured local trials and replica promotion. | Resolve dashboard variability, cloud failover, identity load, security and privacy review, 30-day observation. |
| P1 11 Calls | Consent-referenced payer call request on unavailable eligibility, handoff, pending lookup and structured result. | A contracted voice system, authorization and consent controls, recordings policy and actual calls. |
| P1 12 Patient finance | Estimated responsibility, independently approved installment plan, consent reference, due dates and amount-matched partner receipts. | Assistance screening, patient self-service checkout, processor integration, refunds, failed payments and collections compliance. |
| P1 13 Benchmarks | Permission and expiry checks, signed peer hash in deployed profile, minimum group size and organization count. | A representative, licensed national cohort and multi-customer exchange agreements. |
| P1 14 Negotiation | Reprice complete encounter groups under an adjustable uniform rate change with site and EHR breakdown. | Negotiation alternatives for carve-outs, volumes, removals and contract-specific terms. |
| P1 15 MSO | Site and EHR rollups with ledger comparisons, concentration and aging. | Continuous connectors and customer-authorized organizational hierarchy. No implicit cross-tenant access. |
| P1 16 Quality | Signed external vendor result and scope comparison against reference fixtures, denominator dispositions, existing [IDSS rendering](REGULATORY.md). | Licensed HEDIS specifications, certified vendor or own certification, authorized filing and receipts. |
| P1 17 Charts | Task-based evidence requests and patient-matched document digests. | Retrieval network contracts, remote document access, indexing and verified content. |
| P1 18 Workforce | Deadline and contribution ranking with capacity-aware allocation, unassigned overflow and independent decision controls. | Durable staff calendars, escalation, reassignment and production staffing. |
| P1 19 ROI | Existing 90-day assisted and usual comparison plus route fee deduction and hold when contribution is nonpositive. | Adequate sample size, assignment audit, observed cash, reversals and independent customer reconciliation. |
| P1 20 Payer shifts | Three rolling 30-day periods, worsening-rate alert and bounded next-period trend. | Tested forecasts by payer, specialty and cause. Trend does not establish policy change. |

### Ten commercial capabilities

| Capability | Where to evaluate it | Decision boundary |
|---|---|---|
| 1 Revenue leakage | Portfolio, optional performed-services ledger | Verify missing charges, units, write-offs, secondary amounts and open balances manually. |
| 2 Payer intelligence | Portfolio history and peer groups | Supplied permitted aggregates only. |
| 3 Authorization concierge | Eligibility → chart → clinical review → authorization | Exceptions held for staff. |
| 4 Contract copilot | Proposal change and signed schedule differences | Structured terms and rate scenario only. |
| 5 Patient financial intelligence | Estimate → plan review → installment receipts | No card data or direct debits. |
| 6 Documentation intelligence | Chart requests, evidence references, existing IQ review | No automatic diagnosis or clinical edits. |
| 7 Revenue digital twin | Simulation Lab and [historical calibration](SIMULATION-VALIDATION.md) | Forecasts depend on supplied assumptions. |
| 8 Recovery optimization | Ranked review queue | Expected contribution uses an assumed success rate and pursuit cost. |
| 9 Acquisition diligence | Portfolio by site and EHR with optional ledger | Review indicators only. |
| 10 Outcome assurance | Pilot scorecard, contract and cash comparisons | Identified variance and observed receipts are separate from incremental ROI. |

## Partner workflow and deployment

The [API](../revenue_api.py) stores one supervised case per tenant, site, EHR, appointment and procedure. Use complete encounter groups for pricing. The operational workflow supports single-procedure cases. Do not split a multi-line encounter to force a match. The new workflow uses a separate tenant case journal. It does not populate the legacy claim ledger or automatically transmit X12.

1. POST /revenue with op create, rev 0, rates as CSV text, a minimized FHIR bundle and approved case fields. See [lab_revenue.fixture](../lab_revenue.py) and [the full request sequence](../test_revenue_ops.py). Use case IDs unique within the route. The request saves eligibility work.
2. A partner worker POSTs op pull, id and rev. The pending job contains kind, body and a stable key. Each partner must guarantee idempotent PUT by key and support GET reconciliation. [revenue_partner.py](../revenue_partner.py) accepts case, revision, rates file and optional --lookup. It only calls the approved HTTPS endpoint and refuses synthetic jobs. Supply MEDOPS_REVENUE_URL, MEDOPS_REVENUE_TOKEN, MEDOPS_PARTNER_URL and MEDOPS_PARTNER_TOKEN from the approved runtime. Never place secret values in source control.
3. The partner returns a signed envelope for op receive containing tenant, id, route and response. Response includes key, globally unique receipt within tenant and status. Pending preserves the job key. Never blindly retry an uncertain delivery. Query by key, reconcile, then supply the signed receipt. A rejected response is held. Duplicate identical receipts return the current revision. Conflicting receipt reuse or stale revisions fail.
4. Review in Revenue operations using a different authorized actor. Decisions require a ticket and stage-specific attestations. Use the original clinical and financial sources. The workflow relies on supplied deposit totals and partner assertions. These do not replace independent 835, EFT and bank evidence. The example settlement sequence is in [lab_revenue.reply](../lab_revenue.py).
5. The first installment is due at approval, subsequent installments 30 days after each settlement. Payment estimates apply copay and remaining deductible before coinsurance, capped at remaining out-of-pocket exposure. Confirm actual benefits and liability independently. An installment job is a request to a partner. The base software cannot collect funds. Terminal holds require manual reconciliation outside the automated path.
6. Review op get for an individual case. GET /revenue lists up to 500 for the tenant. POST portfolio evaluates submitted data without persisting it. Optional keys include ledger, peers, permission, valid_until, history, outcomes and fee_per_route. See tests for field-level examples. Amounts are whole cents and 100 basis points equals one percentage point.

**Deployed access** requires the Revenue product and OIDC. Admins can review case state. Intake requires revenue_intake and decisions require revenue_reviewer in addition to admin. A dedicated revenue_partner principal must hold only that client role and can only pull and acknowledge permitted jobs. Keep the existing signed analytics and EDI release gates enabled. The chart's read-only advisor mount can hold the signed release file. Configure MEDOPS_REVENUE_RELEASE with the mounted path and MEDOPS_REVENUE_AUTHORITY with a separately controlled Ed25519 public key in the API configuration.

A release envelope stores base64 payload and signature over the exact payload bytes. The payload binds scope revenue-partner-v1, synthetic false, tenant, payer, route, image, issued, expires, owner, reviewer, partner_key, endpoint, sites, ehrs, operations, channels, rates_hash and optionally model and peer_hash. Use the repository digest function on the exact rates string or peer array. Confirm consent, licensing, route capabilities and partner agreements before authorizing each channel. Deploy per approved route. Keep authority keys separate. The partner protocol is a MedOps interface that requires counterpart implementation.

## Model, policy and quality

Run `python denial_model.py records.jsonl 2025-01-01 2025-12-31 model.json` with pseudonymous id, payer, specialty, observed, filed, adjudicated, denied and features in each line. Use ISO dates and boolean features authorization_missing, documentation_missing and eligibility_mismatch recorded strictly before filing. Adjudications before cutoff train the model, later feature observations form the holdout. Straddling claims are excluded. The model estimates conditional frequencies with smoothing. Sparse cells pool across supplied groups. Fewer than 25 pooled examples or an unseen payer-specialty pair produce abstention. POST predict with payer, specialty and features. Only the sandbox accepts a caller-provided model. No score authorizes filing.

Run `python revenue_watch.py folder` periodically on approved signed current.json and candidate.json snapshots. Set MEDOPS_POLICY_AUTHORITY and the approved EDI_TENANT and EDI_PAYER. Snapshots carry tenant, payer, issued, expires, sequence and rates. Candidate previous must match the prior payload digest. Optional outcomes.jsonl and model.json require current model_hash. Later adjudications test coverage, precision, recall and Brier deterioration by payer and specialty. Exit 2 requires investigation. Publication or rollback remains a signed reviewer decision.

Run `python revenue_assurance.py panel reference vendor expected scope` on five signed envelopes. Configure distinct MEDOPS_IQ_PANEL_KEY, MEDOPS_IQ_REFERENCE_KEY, MEDOPS_IQ_VENDOR_KEY and MEDOPS_IQ_SCOPE_KEY public keys. Panel contains tenant and roster keyed by pseudonym with group and flagged. Reference contains tenant, cohort digest of sorted keys and reviews keyed by pseudonym. Vendor and expected follow [IQ qualification](../iq_qualification.py) with matching tenant. Scope binds tenant, plan, segment, period, versions digest, measures, certificate_ref, license_ref, vendor, minimum, start and expires. Use qualification fixtures containing Met, Gap and Excluded for each measure. The checker does not authenticate a certificate against an issuing registry.

## Reproduce and interpret the campaign

Use an isolated test host and the [Lab setup](SIMULATION-VALIDATION.md). Keep files outside the repository. Preserve failed trials. Run sequentially and inspect exit statuses.

```sh
export PYTHONPATH=.
python -m unittest -v test_revenue_ops test_simulation_lab
python simulation_lab.py screen.json --size Enterprise --preset "Eligibility screening" --idss "$IDSS_ARCHIVE"
python checks/lab_concurrency.py > payment.json
python checks/lab_failover.py > drill.json
python checks/lab_concurrency.py --denial > denial.json
python checks/lab_concurrency.py --denial > repeat.json
python checks/revenue_campaign.py screen.json payment.json drill.json denial.json repeat.json > campaign.json
```

The saved run covers a ten-year synthetic market with 10 million members and one billion claims. Final-year shadow recall was 96.16% and precision 95.52% on 100 million claims under the assumed eligibility signal. The separate 100-encounter rehearsal injected short payments, 10 call requests and scripted partner approvals. Two cases were held, 98 completed, 29 appealed and 294 installment receipts reconciled. The $1,333.85 simulated recovery is an arithmetic check. No live money moved. The smaller nine-preset exercise intentionally includes failures under disruption.

Three payment trials passed the original local HTTP checks. The six additional denial trials used local signed identities, a small synthetic model and direct Gunicorn pools. All had zero request errors. Worst prediction p95 was 34 ms. One dashboard trial reached 3,013 ms against a 2,000 ms threshold. The repeat stayed at or below 1,296 ms. The campaign exits 2 and retains the miss. Availability checks use modeled downtime. The separate PostgreSQL drill recovered all 2,000 entries with manual promotion on one machine. No live cluster, external OIDC, third-party acceptance or 30-day production telemetry was tested.
