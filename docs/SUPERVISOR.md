# MedOps operating supervisor

Start in shadow with one enrolled practice and payer. No practice has established these production results through the synthetic checks. This change does not deploy infrastructure, commission an exchange route, or authorize a real transaction.

## Responsibility and authority

Temporal runs the existing operations cycle, with a five-minute wait between completed cycles. The worker imports independent evidence, evaluates each practice, schedules work, handles receipts and runs advisory jobs. Postgres stores practice state, revision checks, events, jobs, EDI and journals. Existing outbox workers deliver configured integrations. The Reliability screen distinguishes the configured phase from permission to start work now. The 14 responsibilities combine software services, advisory tasks and staff review. They do not require 14 language models. Model output never approves release.

| Area | Software work | Human decision |
|---|---|---|
| Intake, eligibility, coding, authorization | Validate and route files, check dated rules and flag missing prerequisites | Resolve mismatches and confirm coverage or authorization |
| Denial intelligence, clinical evidence, appeals | Flag likely denials, link source records, build drafts | Verify evidence, codes, medical reasoning and filing authority |
| Contracts, receivables, reconciliation, billing | Reprice, schedule status inquiries, compare receipts and calculate fees | Confirm terms, resolve differences, approve financial entries |
| Compliance, quality, operations | Monitor evidence, labelled outcomes and delivery health | Investigate incidents and approve phase changes |

1. **Shadow** allows internal work and comparisons against independently handled real outcomes. Deployed partner submissions and production EDI starts are held. Test traffic, receipt polling, manual records and separate subscription services have their own controls.
2. **Supervised** adds individually authorized sends including one-time status checks on filed claims. All existing enrollment, role, payment, document, route and transaction requirements still apply where configured.
3. **Exception** adds bounded automatic status checks for filed claims with explicit standing approval. Configure MEDOPS_STATUS=enabled and the authorized partner before collecting evidence. Review the destination and schedule for each case. Claims, appeals, clinical determinations, cash posting and write-offs receive no blanket autonomous permission.

In Reliability, an admin requests the next phase with a change reference. A different admin with operations_reviewer and a review reference must approve within 24 hours, before the evidence changes or expires. Review the production EDI permit, selected tenant, workflow coverage and journal reconciliation first. A supervised-to-exception promotion requires a full 30-day supervised window. A mixed window may sustain the current release during transition but cannot promote it. A new report invalidates a pending request.

Dispatch checks run again when work starts. Missing, expired or failed evidence, stale integration health, an expired permit, unresolved delivery, overdue open filings and credits awaiting review can hold new work. The periodic assessment or an adverse report returns active practices to shadow. A deployed Pause or Return to shadow also cancels queued partner requests, resets queued EDI approvals and disables standing schedules. Acknowledge and reconcile in-flight work with the partner before any further attempt. Resolve the incident, renew evidence, resume a pause with another administrator and obtain new phase approvals. Never resubmit based solely on a timeout.

## Rolling production targets

| Measurement | Gate |
|---|---|
| HTTPS readiness over 30 days | At least 99.95%, equivalent to 21 minutes 36 seconds downtime. One-minute sampling permits 21 missing or failed minutes. |
| Correct reviewed transactions | At least 99.9% |
| Duplicate postings, unauthorized submissions, missed filing deadlines, unexplained payment differences | Zero each |
| Denial precision and recall at score 70 or above | At least 90% and 95% respectively |
| Recovery drill | At most 300 seconds of lost data and 1,800 seconds to verified operation |

The initial minimums of 1,000 reviewed transactions, 100 predicted positives and 100 actual denials are operating choices. They do not guarantee statistical confidence. Measure each practice independently. Missing denominators are unknown. A readiness probe checks HTTP and database reachability only. Test the actual payer workflow separately. Recovery targets require independent backup, failover and restoration exercises.

## Independent monitoring procedure

Run outside the application from a checkout with the Python dependencies installed. Use a persistent monitor database. Run once per UTC minute, alert on nonzero exit and retain the monitoring history. Failed retries in the same minute cannot overwrite a failure.

```sh
PYTHONPATH=. python checks/measure_slo.py probe observations.db "$PUBLIC_URL"
python reliability.py route
PYTHONPATH=. python checks/measure_slo.py compile observations.db "$PUBLIC_URL" \
  --manifest window.json --transactions transactions.csv --predictions predictions.csv > payload.json
```

Calculate the route digest with the deployed route settings. Use the exact public URL, immutable image and tenant. Supply this manifest shape with actual values. The example uses exercise evidence and cannot promote.

```json
{
  "target":"https://app.example.invalid", "tenant":"practice",
  "phase":"shadow", "kind":"exercise", "image":"replace-with-image-at-digest",
  "route":"replace-with-route-digest", "end":1796083200,
  "verified_restore":true, "financial_reconciled":true, "complete":true,
  "restore":{"last_recovered":1796079600,"incident":1796079720,"operational":1796080320}
}
```

Use epoch seconds, an exclusive minute-aligned end and distinct opaque IDs per file. Supply the full eligible population, including independently detected omissions. Use 0 or 1 for each indicator. Match each forecast to a later adjudicated outcome. Record the original phase on every row and mark the manifest mixed for a transition window.

```text
id,tenant,phase,at,incorrect,duplicates,unauthorized,missed,unexplained
id,tenant,phase,at,forecast_at,score,denied
```

The independent verifier must compare source counts, filing logs, authorizations, receipts, journals and bank evidence. Verify the recovered data timestamp, incident time and time at which service was usable. Set completeness, restore or reconciliation flags false if unsupported. Sign adverse findings promptly and use Pause for urgent incidents. Only real observations qualify for kind production. The compiler cannot prove input completeness.

Sign the exact bytes of payload.json with an external Ed25519 key. Publish JSON containing payload and signature, each standard base64 of the respective bytes. Keep signing keys outside MedOps. Use a separate monitoring key from the EDI approval key. Set MEDOPS_SLO_AUTHORITY for commissioning and use the identical base64 raw public key in ConfigMap medops-monitor-authority under publicKey. Restrict changes to independent operators. The production chart mounts the medops-monitor-report ConfigMap key report.json on the Temporal worker. Replace it every 12 hours with a newer envelope or import through Reliability. Both paths verify the same evidence. Reports expire after 24 hours. A missed renewal requires reapproval. Changing route or image requires fresh matching evidence.

Run python -m unittest test_supervisor and follow [the dispatch drill](AUTONOMY.md) and [release procedure](RELEASE.md). Keep live operations held until external acceptance is complete.
