# MedOps IQ operator guide

For the separate payer-only application, see [MedOps IQ for payers](IQ-PAYER.md). The shared suite described below remains available.

[Population Intelligence and the synthetic review exercise](POPULATION-INTELLIGENCE.md)

See the [production handoff](LAUNCH.md) for mandatory product qualifications, the initial pilot and release checks.

IQ is a native MedOps workspace written from public [iQuartic product descriptions](https://iquartic.com/products/). The [capability map](INTELLIGENCE.md) describes the differences. This release shares case, tenant, revision and reviewer controls. There is no connection to iQuartic infrastructure or claim of vendor equivalence. The four product cards share one application and billing account. The service checks IQ bundles against the tenant's paid contract. Risk and Quality currently share one cohort entitlement.

## Launch order

| Product | First buyer and workflow | Evidence to obtain |
|---|---|---|
| Revenue | PT, rehab, sports medicine or orthopedic practice. Reconcile remittances, exceptions and recoveries | Clearinghouse acceptance, scoped payer transaction tests, deposit reconciliation and a fresh [payer check](PAYER-ACCEPTANCE.md) |
| Integrity | Same practice or its authorized auditor. Validate a sample of appeals against source charts | Terminology rights, independent extraction validation, audit findings and corrections |
| Risk | MA plan. Review plan score variance and missing historical categories | Model parity by segment and vintage, licensed reference data, vocabulary rights, independent validation |
| Quality | Plan or ACO. Review gaps and exclusions | Authorized specifications, applicable measure certification and reference data rights |

Start with retrospective shadow work. Match posted collections back to deposits, adjudicate every disagreement and count unsupported recommendations as errors. Separate the operator, coder and independent audit roles. Suspend expansion for unresolved identity conflicts, duplicate postings or material audit discrepancies. Use the [outreach plan](OUTREACH.md) for pilot recruitment. No outreach is sent by these steps.

## Cross-product review

1. In a single authorized tenant, approve a versioned library, extract a chart against a claim and finish coding, verification and any pending audit. Keep full documents in the approved source system.
2. Load and independently review a plan under Population. Use an explicit four-digit string `service_year` when the chart year differs from `period`. This release supports one service year per plan period. The original cohort must be retained by the customer.
3. Select Link chart evidence. Verify the authorized identity crosswalk, service date, target mapping and actual source. Enter a member key, missing risk category or open quality measure, chart, supported span number starting at 1 and external review reference. The server checks the target, year, span, duplicate and existing member binding. A human must validate the initial identity and clinical mapping. Do not combine unrelated provider and plan tenants.
4. In IQ an independent reviewer accepts or returns the evidence. Production acceptance requires current evidence for Integrity and the target product. A pending audit, changed chart or lapsed product evidence holds accepted links. Reviewers can return pending items even when evidence has expired. Follow-up suppression remains in force. Acceptance never recodes the claim, closes a measure, modifies the original RAF or sends a submission.

## CMS scoring

Obtain the 2026 midyear/final [CMS Python archive](https://www.cms.gov/medicare/payment/medicare-advantage-rates-statistics/risk-adjustment/2026-model-software-icd-10-mappings) through an approved channel. Keep it outside Git. The runner checks the outer SHA-256 before extracting the V28 T v3 package, runs its own transform with age edits enabled in a temporary directory and maps surrogate IDs back to cohort keys. Use protected temporary storage, restrict access and clean up retained inputs, logs and outputs under the customer's retention policy.

Use Python 3.12 with pandas 2.3.3 and PyYAML 6.0.3 on a separate approved scoring host. Supply the exact original Medicare Advantage cohort JSON with period "2026". For every pseudonymous key provide the following input shape using validated demographics, enrollment segment and eligible source diagnoses. This example is synthetic.

```json
{"M1":{"dob":"1950-01-01","sex":1,"orec":0,"ltimcaid":0,"nemcaid":0,"segment":"COMMUNITY_NA","diagnoses":["E119"]}}
```

Use CMS field definitions in the package readme. Supply uppercase undotted codes. The adapter requires at least one diagnosis per person. Never fabricate a code to pass the check. Eligibility, code validity, enrollment classification, acceptable data sources, normalization and final payment remain external. This adapter covers the nine V28 output columns for this release only. It does not run ESRD, RxHCC or other vintages.

```sh
python cms_v28.py cms.zip cohort.json people.json > scores.json
python -c 'import cms_v28,json; print(cms_v28.digest(json.load(open("scores.json"))))'
CMS_ARCHIVE=/protected/cms.zip python -m unittest test_iq_bridge.IQ.test_cms_release
```

Run tests in the MedOps test environment with scoring dependencies installed. In live mode have the independent authority verify the release, inputs, cohort, chosen segment and output. Sign a JSON object containing `tenant`, `kind` equal to `CMS-HCC-2026-T` and `digest` from the command above. Add the envelope described below under the top-level `attestation` key in scores.json. Import through Population → Compare CMS scores. A different reviewer compares the original digest, reviews each delta (calculated minus supplied in units of 0.0001 RAF) and returns or reconciles. A reconciliation records review and does not assert equality. Preserve the underlying validation record. Test alternative demographic, hierarchy, interaction and enrollment fixtures against independent expected outputs before relying on results.

## Approval evidence

Set Helm `iqAuthority` to a ConfigMap containing `publicKey`, the Base64 raw Ed25519 verification key. Pin the deployment image by digest. The signing key stays with the independent approval service. Create a protected evidence directory containing scope.json and one distinct PDF named for each check in `SHARED` and the product's `PRODUCTS` entry in iq_bridge.py. Use the exact image, tenant and scope. Record dates as ISO calendar dates. Example structure only follows.

```json
{"tenant":"example","image":"registry/medops@sha256:<digest>","product":"Integrity","scope":"Approved customer and version references","issued":"2026-12-01","expires":"2026-12-31","approved":true}
```

Run `python iq_evidence.py /protected/evidence > manifest.json`. The custodian must inspect the source documents, applicability and approval before signing the exact file bytes. Encode the signed bytes and detached signature separately as standard Base64 in a JSON envelope with keys `payload` and `signature`. Upload in IQ → Check product evidence. The system checks signatures, coverage, distinct hashes, tenant, image and expiry. The maximum validity is 90 days and replacements must have a later issue date. Rotate the trust key to invalidate compromised approvals. Scope is descriptive and requires human review. The checklist cannot independently verify the substance of PDF files or confer licensing, certification or permission to transmit. Existing EDI and autonomy controls still govern dispatch.

## Offline clinical validation

Use authorized, independently adjudicated records in a protected environment. Supply an array of objects with stable pseudonymous patient ID, distinct annotator and reviewer identifiers, a group such as specialty or OCR modality, a preassigned patient-level split and exhaustive positive diagnosis spans. Page numbering begins at 1, offsets begin at 0 within each page and use Unicode characters. Separate pages with form feeds. Include missed phrases in the gold labels. Example of one record follows.

```json
{"patient":"T1","body":"example finding","split":"test","group":"PT","annotator":"A","reviewer":"B","affirmed":[{"page":1,"offset":0,"length":15,"code":"DEMO-A"}]}
```

```sh
python iq_validation.py adjudicated.json library.json > baseline.json
python iq_validation.py new-test-only.json library.json baseline.json > monitoring.json
```

The first command trains a logistic classifier using context words, word pairs and chart features. Include both positive and negative candidates in train and independent test patients. The second reuses the model and reports group-level metric changes. Inspect extraction recall, precision, end-to-end recall, missed findings and candidate Brier score. Empty denominators are null. Keep model files and hashed features protected. No weights or patient data go to an external AI provider. A signed model may run in shadow mode. Its predictions never change production decisions. It requires clinically representative validation, review of subgroup errors, controlled model promotion and ongoing monitoring before operational use. An advanced clinical language model, independent datasets, national benchmarks and certified HEDIS calculations are outside this release.

## Operational configuration

Existing paid plans retain the full suite by default. For a Revenue pilot with chart review, set the deployment environment variable for its existing Stripe tier, for example `MEDOPS_PRODUCTS_PRACTICE=Revenue,Integrity`. Supported bundles are Revenue, Revenue with Integrity, or the four products together. Use comma-separated exact names without spaces. Use the uppercase plan suffix for each tier in either pricing mode. This changes access to IQ chart and cohort views and actions. Existing core RCM permissions, prices, payment collection and the billing account remain unchanged. A demo bypasses payment checks. Review entitlements against signed contracts before deployment. Live RCM approval, filing and appeal dispatch for claims with charts require current signed Revenue and Integrity evidence in addition to existing controls.

### Encounter selection

Run `python iq_prepare.py encounter bundle.json selection.json > chart.json` in an authorized environment. Supply a local FHIR R4 Bundle and an explicit selection like the following.

```json
{"patient":"Patient/p","encounter":"Encounter/e","documents":["DocumentReference/d"],"service":"2026-01-01","source":"REF-1","claim":"CLAIM-1"}
```

Select up to 20 current final documents referencing one finished encounter and the same patient. Only one inline plain-text attachment per document is accepted. The selector omits patient demographics and retains a provenance digest. Text can still contain identifiers. Preserve source evidence privately, verify identity independently and use Extract chart evidence under Charts. The service date must match. The existing linked FHIR connector remains available.

### Medication terms

For a dedicated tenant set Helm values `medicationClaim`, `medicationTenant` and `medicationDigest` to a read-only PVC name, exact tenant and SHA-256 of terms.csv. The file must have the header `term,code`. Use unambiguous ASCII names up to 100 characters starting and ending with a letter or digit. Codes may contain uppercase letters, digits, periods and hyphens up to 24 characters. Validate the vocabulary, license, casing, local abbreviations and memory use before mounting. Update the digest and roll the API deployment for each new version. A prefix index finds the longest exact whole name and marks overlapping aliases as context only. The existing 150-span chart cap still applies. This is independent of the 250-term manual library. It does not infer indications or recommend medication.

### Shadow deployment and benchmarks

Use the same signing envelope and IQ authority as the approval workflow. Every signed input has tenant, image, issued and expires fields and a validity window of up to 90 days. The approver must validate matching scope, customer, intended use, training rights and cohort comparability. The dashboard suspends inputs on signature, image, evidence or expiry mismatch.

* For the model, run `python iq_prepare.py model baseline.json scope.json > candidate.json`. Supply exactly the four common fields above plus `validation`, the approved Integrity nlp_validation PDF digest. Use the original approved version, source and terms as the training library. The candidate contains weights and the library hash. Have an independent custodian validate and sign it. Upload the envelope via Charts → Load shadow model. The live service supports at most 30,000 weights and an envelope under 900,000 characters. New eligible candidates are scored in memory. The API hides individual scores. Aggregate metrics use only supported and unsupported decisions on verified charts without an outstanding or failed audit. These are candidate metrics. Measure missed extractions separately using exhaustive annotations. A new library suspends the previous model.
* For peer rates, supply the four common fields plus kind equal to iq_reference, the Quality benchmark_rights PDF digest as rights, cohort equal to the original plan digest, exact segment and period, source, population description and rates. Rates must cover every reported measure, for example `{"DEMO-Q":{"met":40,"eligible":50}}`. Each peer denominator must be at least 30. Upload the signed envelope under Population → Load peer rates. Active measure-specific rates replace the single baseline for provider comparisons. Expired rates are marked suspended and comparisons revert to the supplied plan baseline. These files contain aggregates, never beneficiary rows.
* IQ shows the earliest subsequent reviewed annual cohort with the same plan, segment, version, provider and member key for each accepted link. The chart and retrieval worklist also show the result. Missing or changed data never closes the original item. Counts refer to evidence links, not distinct beneficiaries. A later observation does not establish that the intervention caused it.

## Release decision

Run `python certification.py`, `python enrollment.py` and `python commission.py /protected/evidence` against the intended environment. A green build demonstrates software checks only. Obtain customer approval, representative clinical validation, a documented privacy and security assessment, applicable rights, payer testing, reconciliation and operational sign-off before any live pilot. Keep payment and patient-contact operations disabled without explicit authorization.
