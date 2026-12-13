# Regulatory release runbook

Keep live pickup disabled until the health plan approves the exact organization, reporting period, scope, source reconciliation and transfer process. The application prepares a file and publishes it to a protected pickup directory. An enrolled transfer service or authorized person completes delivery. No CMS client, IDSS session, private keys, licensed definitions or customer data ship here.

## 1. Prepare approved input

Use the [Risk and Quality workflow](RISK-QUALITY.md) with signed [IQ qualification](IQ.md). Export the approved JSON report. Use a dedicated protected runner, umask 077 and encrypted storage outside the repository. Each profile is scoped to one report and one file.

**Quality** — Obtain the [NCQA final MY 2026 package](https://www.ncqa.org/hedis/data-submission/idss/) from the December 9 release. The exact archive is pinned by SHA-256 in idss.py. Review changes before adopting a new package. Keep the licensed source and the vendor's certification scope available for audit.

```sh
python idss.py "$IDSS_ARCHIVE" worksheet.json --line Medicare
python idss.py "$IDSS_ARCHIVE" preview.xml --results results.json
python filing.py report.json profile.json results.json prepared --archive "$IDSS_ARCHIVE"
```

Select Commercial, Exchange, LTSS, Medicaid, MedicaidQrs or Medicare. MedicaidQrs contains non-HEDIS MAC QRS measures. Use --measures followed by specific codes for a subset approved for the submission. Supply certified vendor output in the worksheet shape, including exact metadata, versions where requested, and every field for every selected row. Preserve metric names and stratifications. Use blanks only where permitted. Never fill unknown values with zeros. Validate required measures, applicability, suppression, eligibility, rates and product-specific audit rules independently. XML validation checks structure. This adapter does not calculate licensed specifications or confer NCQA certification.

Use the year of measurement in the Quality plan period. For a different service year than the MA payment year, import a separately identified reporting cohort. Use Commercial for Exchange, Medicaid for LTSS and MedicaidQrs, and Medicare Advantage for Medicare. Use full validated populations. The current 1,000-member cohort limit prevents general plan-scale reconciliation. Never release a partial cohort as a plan total.

**Risk** — Prepare an independently verified MA encounter interchange from the source system. Follow the [CMS encounter guide](https://www.csscoperations.com/internet/csscw3_files.nsf/F2/ED_Submission_Processing_Guide_20221130_v5.2.0.pdf/%24FILE/ED_Submission_Processing_Guide_20221130_v5.2.0.pdf) and current submitter companion guides. Confirm contract, service dates, control numbers, encounter eligibility, provider identities, source-to-claim lineage and correction semantics externally. A reconciled score report alone cannot generate a billable encounter.

```sh
python filing.py report.json profile.json encounter.837 prepared
```

Supply one ASCII tilde-terminated 837P or 837I interchange, up to 1.9 million characters and 20,000 segments. The adapter checks the envelope and X12 guide, counts claims and wraps the file in 80-byte blocks with CRLF. Coverage excludes DME-specific processing and automated chart review record construction. Validate final naming and transfer mode with the enrolled channel.

## 2. Configure the file profile

Provide JSON with the following fields.

| Field | Value |
|---|---|
| tenant, period, cohort | Exact report strings |
| image | Exact IQ-approved deployment image including digest |
| route, usage, filename | IDSS, ConnectDirect or TIBCO. T for offline rehearsal or P for release. Use an approved unique basename without patient identifiers |
| issued, expires | ISO dates. Expiry is exclusive and at most 30 days after issue |
| checks | Object mapping each evidence name below to a distinct SHA-256 hex digest of the original evidence file |
| Risk only | sender and receiver matching ISA06 and ISA08 |
| Quality only | line, organization and submission as strings, plus crosswalk as an array |

Risk checks require enrollment, companion_guide, coding, encounter_validation and authorization. Quality checks require license, measure_certification, audit, validation and organization. The first two must match the signed IQ measure_rights and measure_certification digests. Reviewers must verify the contents and currency of all evidence.

Each crosswalk entry identifies a local measure, an external code, metric and exact strata from the worksheet, plus fields mapping local eligible, met, excluded or gaps to comparable external cells. Include every reported code. Example structure only, with no implied measure equivalence.

```json
[{"measure":"LOCAL","code":"CODE","metric":"METRIC","strata":{},"fields":{"eligible":"Denominator"}}]
```

Only mapped counts are compared across providers. Require independent review of all remaining cells and completeness against the organization's assigned reporting set.

## 3. Provision and authorize

Use a dedicated tenant deployment with AUTOMATION_TENANT, OIDC and both products enabled. Set production=true, filingClaim to an encrypted shared POSIX PVC and filingConfig to a controlled ConfigMap. The API mounts /var/lib/medops/filing. Provision subdirectories staging, evidence, journal, receipts and each permitted route. Require reliable exclusive creation, hard links and directory fsync. Give the API read access to immutable input directories and write access to journal and route directories. Isolate pickup per route. Ensure pickup can read UID 10001 mode 0600 and removes only the directory entry after durable transfer. Never edit files in place.

Copy the three digest-named files from prepared into staging. For IDSS, also place the official archive there under its digest. Place every evidence file in evidence under its digest. Limit each artifact to 16 MiB. Have the filing authority review the exact wire bytes and sign manifest.json. Use the following ConfigMap keys.

- MEDOPS_FILING_AUTHORITY and MEDOPS_RECEIPT_AUTHORITY hold distinct base64 raw Ed25519 public keys independent of MEDOPS_IQ_AUTHORITY. Keep private keys with external authorized signers.
- MEDOPS_FILING_ROUTES and MEDOPS_FILING_PROFILES are comma-separated allowlists without spaces. Use the profile digest in the manifest.
- MEDOPS_FILING_LIVE defaults operationally to disabled. Supply disabled explicitly. Set authorized only after end-to-end partner testing, approvals and backup/restore rehearsal. Roll API pods after configuration changes.

Sign exact UTF-8 JSON bytes. Upload a JSON envelope containing payload and signature as standard base64 strings. The admin with filing_operator stages the signed manifest in Risk or Quality. Another admin with filing_reviewer verifies details, approves and confirms the full payload SHA-256 to release. A pilot cannot publish. Journal reservations prevent blind replay. Handoff means local pickup availability only.

## 4. Reconcile

Configure the approved Connect:Direct or TIBCO transfer client separately. For IDSS, the authorized submitter imports the file, resolves portal checks and completes submission per the [NCQA timeline](https://www.ncqa.org/hedis/data-submission/hedis-data-submission-timeline/). Verify actual recipient, file digest and control identifiers before recording responses. The independent receipt authority interprets the original return and signs the following normalized document. The service checks the evidence hash and signature, without automatically parsing regulator response formats.

```json
{"kind":"MedOps-response-1","tenant":"TENANT","filing":"FILING_ID","payload":"WIRE_SHA256","control":"CONTROL_DIGEST","day":"YYYY-MM-DD","stage":"999","result":"Accepted","evidence":"RETURN_SHA256","reference":"EXTERNAL_REFERENCE"}
```

Use the filing ID and digests in the filing panel. Store the unique raw receipt under receipts by SHA-256. Upload the signed envelope as filing_operator. CMS stages progress through optional TA1, 999, 277CA and MAO-002. IDSS import precedes IDSS submission. Rejected or Partial ends the attempt and requires review. Accepted applies to that stage only. Never infer reimbursement. Preserve case references and original returns without entering patient information into tickets.

If a crash leaves Approved with a reservation, suspend pickup and reconcile transfer logs before any action. A verified first response can restore progress against the exact journal bytes. An uncertain delivery without a response requires manual investigation. Do not delete reservations to force replay. Escalate incomplete transfers and track corrections with new reviewed files.

## Verification

Run the following with approved local archives. Synthetic records exercise XML generation, signed approvals, local pickup and receipt handling. Live release requires external acceptance evidence for each channel.

```sh
IDSS_ARCHIVE=/protected/idss.zip CMS_ARCHIVE=/protected/cms.zip python -m unittest test_pathways test_regulatory
python chart_check.py
```
