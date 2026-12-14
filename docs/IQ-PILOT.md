# Proposed payer pilot and certification packet

**Status** — Draft for review. No plan participation, patient authorization, license, application filing, certification or clinical validation is claimed.

## First partner and decision

Approach the Medicare Advantage quality director and medical director at Johns Hopkins Health Plans about Advantage MD in Maryland. The plan publishes [diabetic eye exam guidance](https://www.hopkinsmedicine.org/johns-hopkins-health-plans/providers-physicians/health-care-performance-measures/hedis/comprehensive-diabetes-care-diabetic-eye-exam). Start with a single question. Can IQ identify cases where the plan's existing eye exam gap list disagrees with independent chart review? Test the value through the number of confirmed discrepancies, review time per record and avoidable chart retrievals. Keep the results out of patient outreach, claims, Stars forecasts and regulatory reporting.

Use closed MY 2025 data for the initial retrospective pilot if authorized. Keep MY 2027 software certification separate. Do not transfer results across measurement years. Confirm the current measure identifier, reporting method and eligibility with NCQA before committing to a scope. Consider glycemic status assessment only after the first study is independently replicated. Run a separate Risk study for recapture review with independent credentialed coding reviewers and a physician. Do not count that study as HEDIS certification.

## Six-week pilot after approvals

| When | Owner | Evidence and decision |
|---|---|---|
| Before data exchange | Executive sponsor, privacy lead and counsel | Signed scope, permitted use, applicable agreements, licensing, data flow, retention, access roster and approval for the study design. Withhold data until approved. |
| Week 1 | Medical director, independent biostatistician | Lock target, cohort frame, source hierarchy, outcome definitions, conflict policy, missing-data treatment, subgroup plan and stopping rules. Confirm feasibility and sample size separately. |
| Week 2 | Payer data steward and sponsor | Deduplicate members, reconcile source totals and patient identity, freeze the untouched holdout and obtain signed authorization. Keep the chart crosswalk in the payer environment. |
| Weeks 3–4 | Two independent qualified nurse abstractors | Independently review each chart without seeing predictions or one another's decisions. Enter only evidence references. Record uncertainty. Do not resolve missing evidence by inference. |
| Week 5 | Independent physician adjudicator with eye-care expertise | Resolve disagreements blind to predictions. Record uncertainty if unresolved. Audit a random sample of agreements outside the software and halt on material issues. |
| Week 6 | Clinical director and independent statistician | Reproduce the confusion matrix. Examine provider and subgroup variation, bias, identity exceptions, reviewer time and source completeness. Sign the findings or hold for remediation. |
| After acceptance | Compliance lead | Bind the aggregate digest to independently verified evidence. Use a fresh holdout after changes. Obtain external certification and reporting permissions separately. |

Proposed engineering thresholds are at least 300 members, 50 per adjudicated reference class, 90% raw reader agreement, zero uncertain outcomes and at least 90% for the lower end of the two-sided 95% Wilson interval for both precision and recall in every class. These are internal starting points, not externally prescribed thresholds. Empty classes fail. A statistician must assess power, sampling weights, clustering, multiplicity and representativeness before use. Do not report unweighted precision from an enriched sample as plan performance. If the cohort lacks sufficient exclusions, hold the study and agree on a larger or separate design. Use the plan's independent source for chart review and qualification. No results from training count toward acceptance.

## Certification workstream

1. The authorized legal entity should request the applicable [NCQA Measure Certification](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/measure-certification/) materials in [My NCQA](https://my.ncqa.org/) under Ask a Question → PCS → Measure Certification. Verify annual dates, scope, required product lines, pricing, licensing, test decks, permitted claims and resubmission rules directly.
2. Decide whether IQ remains an analytical review application using a licensed certified calculation partner or becomes a native reporting vendor. Request written guidance on licensing and certification for each use. A partner's certificate does not establish IQ certification.
3. For native reporting, acquire authorized specifications and implement the applicable measure engine and reporting layouts. Retain traceability from input through exclusions, calculation and export. Complete official testing and resolve findings. Keep the award, covered release, measure list, product lines and validity dates under change control.
4. For plan reporting, coordinate separately with the plan's [licensed audit organization](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/hedis-compliance-audit-certification/about-the-hedis-compliance-audit/). The software vendor's certification and the plan's audit have different purposes. Do not enable commercial claims or submissions on the basis of a synthetic pass.

## Draft sponsor inquiry

**Subject — Independent retrospective validation of diabetic eye exam gaps**

Dear Medicare Advantage Quality Director,

We would like to explore a limited retrospective pilot of MedOps IQ with Advantage MD. Our proposed study would compare a frozen set of quality classifications with two independent chart abstractions and physician adjudication. The plan would retain its chart crosswalk. No patient contact, coding updates or reporting submissions would occur.

Could your quality and medical leadership review the proposed design, data permissions and independent reviewer requirements with us? We would share a synthetic demonstration and a protocol before requesting any data. The deliverable would be an aggregate discrepancy analysis, an estimate of reviewer workload and an explicit decision on whether further evaluation is warranted.

## Draft NCQA inquiry

**Subject — MY 2027 Medicare Advantage software scope and application request**

We are assessing MedOps IQ for retrospective analysis of plan-supplied classifications and potentially a future native reporting product. We would like to begin with the diabetic eye exam measure for Medicare Advantage. Please confirm the applicable MY 2027 identifier, method, certification eligibility and any additional measures or product lines required. Please also clarify the licensing and certification obligations for a review-only application consuming outputs from another vendor.

Please provide the current application, agreement, handbook, testing schedule, fees, licensing instructions, change-control requirements and permitted product descriptions. We have not received certification and will not represent our software as certified before a formal decision.
