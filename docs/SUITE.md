# MedOps Recover, Audit and Prevent

Release scope is synthetic staging. Retain the independent release, payer, privacy, clinical, coding and treasury checks in [the release runbook](PRODUCTION-EDI.md). No vendor agreement, partner connection, licensed rules, customer contract or payment is created by enabling these modules.

## Launch sequence

1. Start **Recover** with one approved practice and payer. Use the Claims tab or an authorized ExplanationOfBenefit read for intake. Build an appeal packet with coding, documentation, policy references and requested relief. The composer uses supplied facts, a reason-specific request and any attached audit calculation. The Agents queue creates coding, documentation and policy review jobs scoped to the current draft digest. The optional configured model sees checklist context, not the evidence. Agents do not verify medical records or adjudicate coverage. An administrator other than the author must review the actual packet before filing in deployed mode. Review checklists are advisory. The approved partner receives evidence and amounts, not attachments. Use the existing partner confirmation controls.
2. Add **Audit** after validating the local fee schedule against real contracts. Start with a limited lookback and confirm the applicable appeal deadlines. Load policy versions and historical service lines. Reconcile every proposed adjustment before opening a claim. Historical zero-balance lines remain eligible for review. If a rule changes, refresh unassigned findings and independently review open claims.
3. Activate **Prevent** for prospective services after validating rules and documenting the correction workflow. Check eligibility, records, authorization dates, units and rule changes. A receipt only indicates an accepted partner request. Record the actual determination, evidence reference, dates and unit limit separately. A distinct reviewer verifies the record in deployed mode. Re-screen after correcting evidence. Verify all clinical and coverage issues with the payer. The application does not automatically block or approve care or enroll a provider.

Measure assisted and unassisted cohorts at 60 and 90 days using the [pilot worksheet](pilot-routes.csv). Benchmarks show current-tenant dollars and closures by payer and reason. Gross recoveries include payments net of reversals, not a causal estimate. Signed, approved external peer summaries are displayed separately. No customer rows are pooled. Compare incremental cash per eligible case and staff minutes separately. Pause rollout on any unresolved deposit difference, missed filing cutoff or duplicate request.

## Inputs and operational controls

All workspace changes use POST /api with the normal revision, session, Idempotency-Key and string fields. Admin actions include financial, rule, audit-conversion and partner controls. Bulk input is a JSON string. Workspaces use a locked per-tenant aggregate, so bound the pilot size and load-test the full history before scaling.

### Contracts, policy intelligence and historical review

An administrator publishes a dated allowed USD amount per unit, unit threshold, authorization requirement, source and unique version per payer key and procedure. Use a payer key specific to a plan and contract. Apply exact normalized procedure identifiers. The latest published applicable version wins. Resolve conflicts manually before publishing. The advanced contract editor also supports single-code case bundles, percentage-of-charge pricing and ranked secondary reductions. See [validation limits](AUTONOMY.md) before importing.

To test, publish Sample Plan, TEST1, rate 95, unit limit 5, authorization Required and a date range covering 2026-01-01. Download the Audit input example or use this JSON array. Submit up to 500 unique line references at once with decimal USD strings. This example has a USD 60 variance even though the posted account balance is zero.

```json
[{"name":"LINE-001","payer":"Sample Plan","procedure":"TEST1","service":"2026-01-01","units":"2","paid":"110","responsibility":"20","other":"0","balance":"0"}]
```

Variance is the positive remainder of allowed rate times units less payer payments, patient responsibility and other documented offsets. No automated write-off occurs. A missing rate, duplicate or invalid line rejects the batch.

Optional Temporal policy polling uses MEDOPS_POLICY_TENANT, MEDOPS_POLICY_URL and MEDOPS_POLICY_TOKEN. The administrator supplies a trusted normalized HTTPS feed with a matching tenant and up to 100 rule proposals. Identical batches are idempotent. A conflicting version fails review. The Audit tab requires administrator publication or rejection. Existing screenings and audits show changed versions. This integration needs a licensed or authorized policy source.

```json
{"tenant":"sample","rules":[{"payer":"Sample Plan","procedure":"TEST1","start":"2026-01-01","end":"2026-12-31","limit":"5","auth":"Required","rate":"95","source":"Schedule A","version":"2026-A"}]}
```

### Risk and automation

A tenant-local categorical naive Bayes model trains at screening time on adjudications recorded before that day. Features include payer, procedure, specialty, eligibility, document status and authorization at screening. At least ten paid and ten denied records are required. The model shows a 0–100 experimental score and up to three adverse factors. Scores of 70 and higher add a review flag. These are engineering defaults without prospective calibration. Validate on held-out data, monitor drift and do not use the output as a determination. Outcomes entered after review lock the service record.

Partner automation is off by default. Configure the established PAYER gateway plus MEDOPS_AUTH=enabled or MEDOPS_STATUS=enabled only after testing the new operations. POST /requests uses kind authorization with claim set to the service reference, payer, partner_reference, procedure, units and service date. Use an authorized partner reference for supporting records. Accepted and rejected concern request intake only. The gateway must translate its own payer-specific formats. A separate constrained 278 response matcher is available in Prevent for partner routes. Schedule automatic status checks only for filed claims. Requests use kind status and return processing, paid, denied or unknown with matching id, kind and receipt. Use GET /requests/{id} for ambiguous responses. A paid response never posts cash. Automatic checks stop at a terminal response, 12 attempts or 90 days. Reminders and escalations use the existing worker and agent inbox. Replace an automatic schedule with a reminder to disable further sends after pending work is resolved.

### EHR connections

Connections lists named FHIR profiles. FHIR_TENANT must match the workspace. The default uses FHIR_URL and FHIR_TOKEN. Additional prefixes are FHIR_EPIC_, FHIR_ORACLE_, FHIR_ATHENAHEALTH_, FHIR_WEBPT_, FHIR_MEDPLUM_ and FHIR_OTHER_ with URL and TOKEN suffixes. Only enabled HTTPS profiles can be selected. The action reads one active ExplanationOfBenefit by ID. Confirm vendor support, token management and authorized scopes or deploy a compatible intermediary. These are configuration slots, not marketplace certifications, SMART authorization or write-back.

### Fees and pricing

Keep existing subscriptions on their current pricing. For a separate new deployment, MEDOPS_PRICING=hybrid selects monthly Starter USD 499, Professional USD 1,500, Growth USD 5,000 or Enterprise USD 15,000. Configure the corresponding Stripe price IDs and commission checks. Do not switch an active installation without a controlled subscription migration. Strategic subscriptions require negotiated terms.

The fee register is separate from Stripe subscriptions. Record an independently approved contract reference and excluded baseline before any claim posting. Preset recovery percentages are 15, 12, 10 and 7 respectively. Strategic uses 500 to 700 basis points. Agreement selection is manual and does not imply authorization under a subscription. Use only after legal and customer approval. Production recording requires MEDOPS_OUTCOME_TENANT, a separate reviewer, and an 835 allocation matched to signed bank evidence. A manual payment or hand-entered bank match is ineligible. Synthetic mode permits simulated 835s. Net eligible cash above baseline is multiplied by the agreed rate and rounded to cents. Only the difference from recorded fees can be issued. Reversals can generate credits. Export the register for finance review. No automatic invoice collection, refund or debit is enabled.
