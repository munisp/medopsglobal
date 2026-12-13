# Risk and Quality | From source data to a reviewed report

Use the Risk and Quality tabs for internal plan operations. Both share the existing Population intake and IQ evidence review, admin role, paid bundle, tenant boundary, revision checks and activity history. Each has a separate worklist, approval and report. The plan pilot includes both products. Use synthetic data for demonstrations.

## Walkthrough

1. Open Population and select **Import events and scores**. The sandbox supplies a two-member example. Enter an input reference. Review the measurement window, coded observations, rules and cohort before approving the inputs. Production requires a second person. Use one unique plan and reporting period per tenant.
2. Compare the original score packet with the saved comparison. Select **Review comparison**, enter the independently calculated digest and record a review ticket. A returned score run may be replaced. The sandbox example contains a 0.0180 RAF difference on M1 and an exact match on M2.
3. In **Risk**, select **Assign**, supply a user ID or @me and a due date. Review each missing historical category, missing visit and nonzero reconciled score difference. A missing category is a review prompt. Verify source records before any decision. The four scenario estimates are alternatives. Never sum them. Only the CMS V28 calculation uses the official software in this pipeline. Other RAF and dollar inputs are supplied by the plan.
4. In **Quality**, review the provider, denominator, exclusions and numerator event IDs. In the demo choose **New observation** for M1 and enter the JSON below. Enter a source reference in the ticket field. Submission leaves the original count unchanged. A separate reviewer's acceptance recalculates the result from 1 of 2 to 2 of 2 while retaining the baseline.
5. For an IQ evidence finding, verify the source chart and link it to the correct member and target in Population. An independent IQ reviewer must accept it before it becomes selectable in the worklist. A later audit hold invalidates use of the link. Evidence acceptance alone never changes a score, closes a quality gap or changes a diagnosis.
6. Accept or return each finding. Reassign returned or held items for correction. Review measures still open after adjudication. **Unable to verify** remains in the report with the unresolved outcome. Review completion is distinct from clinical resolution. Contact suppressions remain visible. No messages are dispatched.
7. A separate approver can approve the completed product report. Use **Download report** with a permitted-use reference. Store the resulting JSON in an approved location. The report includes pseudonymous member keys, internal evidence references and review history. **Record receipt** requires an existing export, the report digest and an external reference. It records a manual acknowledgment. There is no automatic transmission or external certification. Reopening preserves prior sign-offs and requires a new approval.

```json
{"id":"new1","day":"2025-04-01","event":"CHECK"}
```

New observations may also be a list of up to 100 qualifying events for the same member. Use unique source event IDs, the original measurement window, and only authorized numerator codes. Denominator and exclusion changes require a corrected input cohort. Reassignment withdraws that task's previous observation batch from the recalculation until a replacement is reviewed. A single accepted event can count toward multiple applicable rules. Review the complete report after every change.

## Prepare a package

Use [synthetic coded events](plan-events.json) and [synthetic CMS inputs](plan-people.json) as the input schemas. Prepare data on an approved local scoring host. The CLI does not send documents to a model provider. Keep inputs and outputs outside Git. Use only pseudonymous keys and coded observations. The scoring host needs the pinned CMS archive and dependencies in the [IQ guide](IQ.md).

```sh
python plan_pipeline.py docs/plan-events.json > /protected/events-package.json
python plan_pipeline.py docs/plan-events.json /protected/cms.zip docs/plan-people.json > /protected/scored-package.json
python -c 'import json,sys,cms_v28; print(cms_v28.digest(json.load(open(sys.argv[1]))["scores"]))' /protected/scored-package.json
```

The first command creates a package without scores. The second runs the official 2026 midyear/final V28 Python software offline. The client uploads the document and score outputs, excluding the scoring input demographics and raw diagnosis file. For deployed scoring add the [signed score attestation](IQ.md) inside the scores object. Its digest covers the original scores object before adding attestation. Verify the issuer, release, eligible diagnoses and enrollment segment independently. The API recalculates the cohort fingerprint and rejects a mismatched packet. Review the inputs before reconciling the scores. A 2026 Medicare Advantage risk report requires reconciliation.

The coded-event engine handles explicit denominator, exclusion and numerator event sets with a minimum count and inclusive date boundaries. Its results are limited to the supplied rules. For other measure specifications use **Import plan cohort** with externally calculated results. Those results are read-only. No licensed HEDIS specifications or certified reporting files are included. Current limits include 1,000 members per cohort, 20,000 observations including corrections, 100 rules and 1.8 million characters per import. The compiled cohort and score packets are each limited to 600,000 characters. Split larger workloads upstream into independently identified cohorts. Do not treat split summaries as a plan-wide rate.

## Controls and verification

Use the [launch procedure](LAUNCH.md) for signed product approvals. Live sign-off and every export check tenant, product approval, image, expiration, report digest and review state. Quality also checks the qualified version identifier. A version label must correspond to the reviewed rule definition. The clinical reviewer remains responsible for source validity. The JSON report digest uses cms_v28.digest on the report field only. The application records internal actor approval. An external recipient must independently authenticate any handoff.

Run python -m unittest test_pathways and python browser_check.py using the repository's browser prerequisites. Set CMS_ARCHIVE to the approved archive to exercise the complete synthetic scoring package test. Real plan acceptance, independent actuarial testing, licensed measures, payer responses, external submission channels and operational performance at customer scale remain separate deployment work.
