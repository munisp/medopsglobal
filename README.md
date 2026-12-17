# MedOps Global

[Review center, EHR coverage and the independent risk evaluation](docs/REVIEW-CENTER.md)

[Company setup and first 90 days](docs/COMPANY.md) · [Regional deployment and recovery](deploy/digitalocean/README.md)

[Launch workstreams and external access checklist](docs/IQ-LAUNCH.md)

[Payer release register and clinical validation program](docs/IQ-RELEASE.md)

[Standalone MedOps IQ payer service](docs/IQ-PAYER.md) · [Clinical validation pilot and certification packet](docs/IQ-PILOT.md)

[Medplum FHIR R4 exchange and deployment](docs/MEDPLUM.md)

[Revenue operations and competitive gap register](docs/REVENUE-OPERATIONS.md) · [Simulation and load evidence](docs/revenue-validation.json)

[Simulation Lab validation and pilot requirements](docs/SIMULATION-VALIDATION.md) · [Screening and mixed-load results](docs/simulation-validation.json)

[Simulation Lab walkthrough and limits](docs/SIMULATION-LAB.md) · [Synthetic acceptance results](docs/simulation-lab-results.json)

[Implementation audit and release requirements](docs/ANALYTICS-QUALIFICATION.md)

[Advanced analytics, healthcare digital twin and 12 agents](docs/ADVANCED-ANALYTICS.md) · [Synthetic benchmark results](docs/analytics-benchmark.json)

[Population Intelligence, synthetic pilot and reference pipeline](docs/POPULATION-INTELLIGENCE.md)

[Recovery intelligence and release guide](docs/AI-RELEASE.md) · [Advisor preview](docs/Advisor.png)

[Insights, alerts and external portals](docs/EXPERIENCE.md) · [Analytics preview](docs/Insights.png) · [Patient preview](docs/Patient.png)

[Dashboards, PWA and native app](docs/WORKSPACE.md) · [Desktop preview](docs/Overview.png) · [Phone preview](docs/Phone.png)

[CMS encounter files, MY 2026 reporting and receipt reconciliation](docs/REGULATORY.md)

[Risk and Quality end-to-end walkthrough](docs/RISK-QUALITY.md)

[Production handoff and evidence checklist](docs/LAUNCH.md)

[IQ product launch, CMS scoring and validation](docs/IQ.md)

[Chart intelligence and product comparison](docs/INTELLIGENCE.md) · [Payer certification](docs/PAYER-ACCEPTANCE.md) · [90-day outreach](docs/OUTREACH.md)

[Specialty review, practice onboarding and six synthetic examples](docs/SPECIALTIES.md)

[Operating modes, reliability targets and promotion runbook](docs/SUPERVISOR.md)

[Automation controls, reliability testing and pilot scorecard](docs/AUTONOMY.md)

[Recover, Audit and Prevent — setup, workflow and limitations](docs/SUITE.md)

**Staging candidate • X12 exchange**

[Production controls, mailbox, EFT matching and release procedure](docs/PRODUCTION-EDI.md)

See [X12 configuration and limitations](docs/X12.md) before enabling any exchange route.

See [the current release guide](docs/RELEASE.md) for Dapr, Kafka, the separate ledger worker, reviewed remittance allocation, payer integration and all acceptance requirements. Synthetic staging only. The 0.2 guide is historical.

A specialty practice denial-recovery pilot for sports medicine, rehabilitation and orthopedics.

## Walkthrough

1. Select a synthetic claim or import the minimal EOB example from docs/example.json. The importer reads an active ExplanationOfBenefit reference and payer display only. The analyst enters disputed dollars, filing deadline, category and owner. This is not full FHIR validation.
2. Try Suggest reason with “prior authorization expired”. A small local multinomial naive Bayes model uses category examples and reviewed text in the current tenant. Confirm the classification or override it. It has no clinical validation and never decides coverage.
3. Prepare an evidence-backed appeal. An administrator approves the draft before an operator records the external payer receipt. The worklist favors deadline proximity and unpaid balance. Confirm actual payer cutoffs before filing.
4. Record partial recoveries with distinct receipts. The app rejects amounts above the outstanding balance. Full payment closes the claim. An authorized closure with a balance is not a recovery.

## Commercial pilot

Start with one approved practice and payer, then expand within the [proposed three-practice, five-payer matrix](docs/pilot-routes.csv). Establish four weeks of baseline denial volume, staff minutes, days to first response, recovery dollars per eligible denial and appeal timeliness. Randomly assign eligible new cases to normal handling or assisted handling where permitted, with the same deadline safeguards. Reconcile actual payments at 60 and 90 days. Price a fixed pilot after measuring labor and contribution. A $1M monthly target would require 40 customers averaging $25,000 per month. No customer commitments or pricing validation are assumed.

An approved partner gateway is required for eligibility and appeal messages. Direct production clearinghouse exchange, clinical decisions and automatic coding are excluded. Before real records, validate privacy obligations, customer and vendor agreements, hosting and offshore restrictions, access logging, data retention and incident response. Reference https://www.hhs.gov/hipaa/for-professionals/privacy/laws-regulations/index.html
## Quick start

Use a clean Python 3.12 environment and synthetic data. From this folder on macOS or Linux run the following commands.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Open http://127.0.0.1:8111 in a browser. The first visit seeds examples. Data persists in local.db. Refresh to see scheduled updates or changes from another operator. The default demo has no live payment, messaging or submission actions. The Export button downloads the current view including activity, which may contain sensitive entries. Keep it private.

For all three languages install Go 1.24+, Rust 1.85+ and Make. In the activated environment run make build test then sh start.sh after stopping the Python demo. Go handles ingress, Python owns business logic and persistence, and Rust runs a calculation with a Python fallback in quick start. Browser screens use plain HTML, CSS and JavaScript. See docs/OPERATIONS.md for production gaps, lakehouse examples, infrastructure options and configuration.

## HTTP contract

GET /api returns rows, actions, metrics, recent history and the current revision. POST /api requires JSON with action, fields (string values including the selected record id) and rev. Set a fresh Idempotency-Key per operation and reuse it only for retries. The server stores a digest of each new key and request per workspace. Reusing a key with a different actor, action or input is rejected. Existing keys retained from 0.3 remain valid. On conflict, reload and reconcile. The forms in web/config.js enumerate accepted field names. The database retains the event index separately from the last 100 displayed events. Deployed mode adds atomic field-level audit records, authenticated metrics, normalized claim persistence, and controlled schema migrations; the administrator /audit endpoint verifies the audit chain.


## Browser verification

After make build, stop the running demo, install Playwright with python -m pip install playwright and run python -m playwright install chromium. Run python browser_check.py from the project root in a clean demo environment with no database or identity variables set. This uses a temporary SQLite database. CHROME_BIN optionally selects an installed Chromium executable.
