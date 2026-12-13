# Specialty operations and pilot acceptance

The current release supports synthetic demonstrations. An independently approved operator remains responsible for the source records, correct modifiers, applicable dates, authorization, benefit utilization, complete encounter grouping, contract terms and submission decision. A successful review creates an internal audit. It never submits a claim, approves care or moves money.

## Demonstrate a full recovery

1. Start the local demo using the project setup in README. Use a clean synthetic database. Choose **Specialties** and select PT. The demo loads the relevant example when opening each form. All six fixtures are in [specialty-examples.json](../web/specialty-examples.json). Replace every synthetic value before using any schema for real work. The deployed interface never prefills these examples.
2. Select **Publish rate and policy**, **Import specialty rules**, **Approve specialty rules**, **Register episode**, **Review encounter**, then **Verify and audit**. Inspect the rule digest, complete service lines and references. Provide synthetic review tickets and confirm each review. An external feed can also stage profiles via the existing authenticated policy import with a profiles array alongside rules. The feed never approves a profile.
3. PT example VIS-PT uses 23 minutes, two units and a fictional $100 rate. With $60 paid and $10 patient responsibility the open variance is $130. Check that one visit and two units are used. For a negative test, change 23 to 22 minutes before verification. Return the held encounter with a correction reference, then enter a corrected version. Returned encounters remain in history and consume no benefits.
4. In **Audit**, independently verify the gap, check the filing date and open the underpayment case. In **Recover**, build an appeal using synthetic references. Check the specialty, version, rule source and calculations. Verify the packet in Claims. In the demo, record the external filing reference, post $130 with a unique receipt, verify the cohort and reverse the receipt. Production bank matching, EFT and remittance controls remain separate.
5. Repeat with OT, SLP, IRF, Sports and Ortho in separate episodes. OT and SLP can also share one Rehabilitation episode when the approved profile, payer, authorization and limits permit. Use the same payer and import all applicable rates and codes for a combined profile. An IRF example uses an externally determined stay group and case rate. It does not calculate a Medicare group or prospective payment.

## Data requirements

Each profile has a specialty, payer product, inclusive dates, immutable version, source, timing convention, procedure specifications and procedure pairs. Procedure identifiers are placeholders. The latest imported independently accepted matching profile applies by service date. Submit complete replacement versions. A changed version blocks prior audit conversions and appeals. Reconcile open work manually before replacing rules. Historical data without a specialty remain Unclassified. Preserve exact payer product keys across rates, profiles and episodes.

Each episode carries an opaque reference, authorization window, visit and unit budgets, payer order and discipline-specific evidence and certification dates. Use independently reconciled remaining benefits at intake. An accepted encounter consumes one visit for one discipline on one day. Same-day visits in different disciplines each count once. The system rechecks capacity and versions in the tenant transaction. It cannot see visits outside the episode or practice. A payer with different accumulation rules requires external review. Never create a new episode merely to bypass a hold.

Supply a complete day with up to 50 lines. Dollar amounts are decimal strings. Units and minutes are whole numbers. Records contain short references to controlled evidence, never patient narratives. The checks confirm evidence references are present. Staff must inspect their content. The assistant flag means an independently determined assistant adjustment applies. The system does not determine the de minimis exception. Review single-line and multi-line allocations separately. The aggregate8 option tests the total threshold and basic line bounds. Manual timing, unsupported exceptions and bundled pairs stop automated progression.

| Service | Checks and verification limits |
|---|---|
| PT, OT, SLP | Plan, necessity and service note references, certification, modifiers, timed and untimed units. Assistant reviews need documented allocation. |
| IRF | Admission, assessment, team, discharge, grouping and stay pricing evidence. One externally priced stay per encounter. |
| Sports | Injury and note references. Additional evidence for injection, ultrasound, imaging or equipment. Secondary coverage and workers compensation require extra payer and incident evidence. No automatic state fee schedule or secondary payer adjudication. |
| Orthopedics | Prior surgery date and code when applicable, global history, laterality, assistant, bilateral reporting and facility or implant evidence. Simple calendar overlap checks do not decide global exceptions. |

Therapy pricing can specify a pricing object with expense_cents and subsequent_expense_bps. Keep one highest expense unit at full rate and apply the specified fraction to subsequent expense components. Do not combine this with a secondary reduction. For applicable lines supply bilateral_bps and assistant_bps from the verified contract. The calculation applies the bilateral factor before the assistant factor. The practice must verify that ordering and cent rounding. A value of 10000 means 100 percent. Use a separate contract product for a different pricing method. Complex bundling, implants, outliers and payer exceptions may require external pricing.

## Production holds

Deploy the updated application in shadow. Use one practice and EDI payer per isolated deployment. In **Practice**, register the display brand, exact EDI payer ID and agreement reference. Attach expiring references for all ten checks. A different administrator verifies each record. The newest record per check governs, so an unsigned replacement places a hold. A missing check, expiration or mismatch blocks deployed mode promotion and new sends. Review billing profitability separately from provider collections. Monthly service revenue and costs are administrator-entered measurements. They are not accounting exports or proof of profitability.

For manually entered, standard audit and FHIR cases outside the reviewed encounter flow, a separate administrator must record the completed external specialty review in Recover after the draft is built. Amendments require fresh review. Existing approved drafts without review require operational reconciliation before cutover. Review agent output is advisory. Independent clinical and financial sign-off is still required.

Every new production permit requires a specialty_validation.pdf record with independent acceptance under [the EDI procedure](PRODUCTION-EDI.md). Require a separate approved validator to return specialtyReview=true for each production 837 in addition to the other checks. Upgrade the validator and reissue the permit before live use. The raw EDI channel is validated independently and has no automatic link to internal encounters. No payer-specific code set, enrollment, credential or clinical approval is included.

Run python -m unittest test_specialties, the existing CI suite and the [recovery and supervisor drills](SUPERVISOR.md). Rehearse one contracted payer and one approved practice before expanding. Verify real EHR mappings, clearinghouse responses, payer decisions, corrections, reversals and bank reconciliation. Require the signed 30-day reliability report and existing release criteria. No synthetic fixture qualifies for production.

## Reference material

- [CMS outpatient rehabilitation documentation and timing](https://www.cms.gov/files/document/mln905365-complying-outpatient-rehabilitation-therapy-documentation-requirements.pdf)
- [CMS assistant modifier examples](https://www.cms.gov/medicare/coding-billing/therapy-services/billing-examples-using-cq-co-modifiers-services-furnished-whole-or-part-ptas-otas)
- [CMS status indicators](https://www.cms.gov/help/status-indicators)
- [CMS MUE releases](https://www.cms.gov/medicare/coding-billing/national-correct-coding-initiative-ncci-edits/medicare-ncci-medically-unlikely-edits-mues)
