# MedOps Global | Chart review and population quality

## Product decision

Build one evidence trail for provider appeals and health plan review. A verified chart reference can support the practice's appeal while an unsupported finding can stop it. Keep plan membership, population analytics, provider billing, marketing and permissions separate. A plan worklist must never change a diagnosis, clinical treatment, claim, RAF score or beneficiary benefits.

This is an independent implementation based on the [iQuartic product descriptions](https://iquartic.com/products/), [solutions](https://iquartic.com/solutions/) and [platform overview](https://iquartic.com/). It does not connect to iQuartic servers. Neither source code nor private specifications, labels, training sets or nationwide claims data were available. Public vendor performance claims are not MedOps results.

| Public product area | MedOps implementation | Acceptance still needed |
|---|---|---|
| SmartAssist | Offline OCR, text and FHIR intake, section tagging, cautious phrase matching, evidence spans, annotation feedback and uncertainty ranking | Validate OCR by document type, entity identity, context, recall and error rates on independently labelled records. No proprietary NLP model, handwriting guarantee or automated de-identification. |
| SmartCoder | Versioned condition, evidence and medication terms. Coder dispositions, source preview, independent review and conflict handling | Supply permitted terminology and mappings. Human review of the complete source is mandatory. The optional read-only medication index requires a customer-supplied catalog. No formulary or full diagnosis catalog ships with the app. |
| SmartCHASE | Four scenario views for members with no recorded visit, prior categories absent from the current input, and open measures. Follow-up and suppression by member | Bring approved plan and benchmark data. Scenario amounts and RAF values come from the plan. A missing category is a review lead only. |
| SmartMSR | Rule compiler for coded events, supplied measure results, denominator exclusions, provider profiles, engagement and historical priority, signed peer comparisons and later cohort outcomes | No licensed HEDIS specifications or certified results. Obtain applicable rights and validate each implementation. |
| Risk Adjustment 2.0 | Cohort comparison with an approved benchmark input, missing category lists, historical event estimates and model scenarios | The [offline V28 adapter](IQ.md) runs the 2026 CMS release for comparison. Validate source eligibility, segment and payment adjustments independently. |
| SmartLens | 33 cohort measures, provider comparisons, financial scenarios, retrieval queue and audit decisions | Validate data completeness, reference matching and statistical thresholds before operational use. No access to iQuartic claims databases. |
| Coding and audit services | Prospective, retrospective and verification queues. Mock, HHS, contract and national RADV labels with sampling and evidence references | Audit labels are work queues. Actual government samples, procedures, submissions, attestations and acceptance remain external. |

## Design and data flow

The existing authenticated MedOps API owns tenant isolation, roles, revision checks, idempotency, persistent storage, activity logs and transaction outbox events. These tabs are admin-only. Production review requires separate people. Use a dedicated practice deployment and separate plan workspace. The current clinical and commercial modules share an admin permission boundary. Do not onboard unrelated customer organizations into a shared tenant. For larger volumes partition cohorts outside the application and validate load before expanding. Plan batches are capped at 1,000 members or 600,000 JSON characters. Browser request size and tenant document growth impose additional limits.

### 1. Charts

Use a clean demo database and synthetic examples in [review-examples.json](../web/review-examples.json). In Charts import and approve the demonstration library. Use Extract chart evidence on an eligible claim. Choose a review type, a historical service date and confirm the patient and encounter match. The sample data populates only in demo mode. The administrator must compare the original source independently. For live data restrict processing to the approved environment, secure evidence store and applicable retention policy.

For offline extraction install Poppler utilities and Tesseract with the appropriate English language data in an isolated processing environment. Run this outside the web server.

```sh
python checks/chart_packet.py scan.pdf CLAIM-123 DOC-123 review.json
```

Use --ocr to force recognition on mixed-image PDFs. The helper supports text, PNG, JPEG, TIFF and up to 20 PDF pages. Validate every page against the original before import. Temporary OCR files, uploaded JSON, local source previews and references can contain protected information. Never put them in Git or a marketing system. Initial chart intake sends text to MedOps for analysis. MedOps stores a digest and locators, rather than the raw text. Do not enter patient names in references or tickets. FHIR intake requires an existing EOB, matching patient reference, final or amended current document and one inline text/plain attachment. The fallback for scans is the offline importer. External URLs inside attachments are never fetched.

Open Review spans and optionally select the original JSON locally for a digest-checked snippet preview. Check page and zero-based Unicode offset on the same text. In the demo use ["Supported","Context","Context"] in that order. Verify independently. A medication or uncertain mention cannot establish a diagnosis. Query returns require resolution. Practice operators must also check omissions, temporality and contradictory records. A reviewed label never automatically changes a code. Confirmed observations rank later review tasks by uncertainty for the same library version and code. Ranking does not train a clinical language model.

Use Create audit sample for one verified record. Each selection uses the ticket and eligible IDs to derive deterministic ordering, without replacement among previously assigned records. Preserve the official sample separately. Pending audits and discrepancies block approval and appeal dispatch on that claim. Discrepancies on unresolved claims route back to correction. If already filed or paid, escalate through the existing reconciliation process. The software cannot recall a submission. Review history remains available. The team appeal composer adds service date and chart digest only. Review actual attachments separately.

### 2. Population

Import a cohort, inspect the pending source and confirm it using an independent reviewer. Use pseudonymous member and provider keys. Supply source and version references to the approved benchmark and model runs. Prior and current categories must share an appropriate crosswalk. Benchmark is in basis points, RAF in ten-thousandths and opportunity in integer cents. Model names V24, Blend 1, Blend 2 and V28 describe supplied scenarios. Never add those scenario totals together. Use exact annual program requirements from [CMS](https://www.cms.gov/medicare/payment/medicare-advantage-rates-statistics/risk-adjustment) and consult [NCQA certification information](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/measure-certification/) before reporting regulated measures.

Supply approved results as Gap, Met or Excluded. Alternatively run python cohort_build.py input.json > plan.json with start, end, plan, rules and observations. Plan follows plan_load in the example, with empty measures objects. Each rule contains measure, denominator, numerator, exclude and minimum. Code lists match any listed event in the inclusive window. Denominator members with exclusions are removed. Count distinct observation IDs against the minimum numerator count. Each observation contains id, member, day and event. Complex temporal and continuous enrollment logic must be computed upstream.

The application flags provider groups of at least 10 eligible members more than 10 percentage points below the supplied common comparison rate. Use only comparable measures in a single benchmark batch. Priority is a smoothed historical provider attainment fraction times historical engagement. Without prior years it uses the current cohort excluding the open record. Next-event estimates require at least 30 labelled earlier-year observations from the same plan, segment, provider, visit indicator and prior event flag, with next_event supplied as a boolean. Define consistent observation windows upstream. These exploratory rates are uncalibrated, unsuitable for clinical decisions or financial reporting. No model-generated value authorizes a claim or changes eligibility.

### 3. Release conditions

Run python -m unittest test_intelligence and the normal CI suite. Check both positive and negative coding decisions, disposition consistency, independent chart audit, rejected and returned claims, signed route verification and plan isolation. Reconcile every pilot receipt. Production release is separate from this workflow. See [payer acceptance](PAYER-ACCEPTANCE.md) and [commercial outreach](OUTREACH.md).
