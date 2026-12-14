# MedOps IQ Simulation Lab

The [revenue workflow campaign](REVENUE-OPERATIONS.md) adds a second model and a supervised workflow rehearsal to the payer engine. Use the new report for the observed dashboard miss.

See the [second validation run](SIMULATION-VALIDATION.md) for the Eligibility screening preset, clinical prioritization, aggregate inputs, multi-tenant trials and failover rehearsal.

**Decision use** — Rehearse staffing, submission failures, review policies and subscription economics before an authorized pilot. Experiments are deterministic for a given seed and software version, except measured HTTP timings. All lab reports carry synthetic true and production_approved false. No part of the lab issues a production permit or submits claims.

## Run an experiment

1. Install the application dependencies and start the [local demo](../README.md). Sign in as a Revenue administrator when using a configured deployment. Open Workspace → Simulation Lab.
2. Run **Baseline**, then **Preflight review** with the same market, staffing and seed. Compare preventable denials, recall and the volume requiring review. Try **Evidence loss**, **Recovery delay** or **Payer disruption** to exercise the failure paths.
3. Under Commercial assumptions, set the contract price, lead pipeline, win and churn rates, staffing ratios, costs and onboarding slots. Compare **Sales slowdown**, **Cash stress** and **Expansion**. Rates labeled bps are basis points. 100 bps is one percentage point.
4. Use Load inputs to edit a saved scenario. Download JSON exports the selected run including inputs, monthly values, engine evidence and a run digest. Compare with selects a second saved run. The newest ten distinct experiments are retained per tenant in lab_runs. GET /simulation returns the tenant history, presets and bounds. POST /simulation accepts a JSON object of numeric assumptions and size. No patient, route, tenant or free-text fields are accepted.

The interactive tiers generate 60,000 claim rows for 2,000 members over three years or 1 million rows for 20,000 members over five years. Use an isolated batch host for the full tier. A batch job has no web request timeout and cannot be launched by the web API. The CLI exports local files separately from web history.

## Reproduce the enterprise report

From the repository root, use fresh output paths with the standard app requirements, Python 3.12, Go and Rust. Keep ports 8099 and 18707 free for the local benchmark and allow at least 16,384 open files. The simulator does not call external payer or regulator endpoints.

```sh
python -m pip install -r requirements.txt -r checks/analytics-requirements.txt
make build
python -m unittest -v test_simulation_lab
python simulation_lab.py baseline.json --size Enterprise --benchmark
python simulation_lab.py review.json --size Enterprise --preset "Preflight review"
PYTHONPATH=. python checks/lab_report.py baseline.json review.json report.json
PYTHONPATH=. python checks/dispatch_drill.py
```

The [published summary](simulation-lab-results.json) includes the two billion-row scenarios and smaller practice runs across the original presets. Keep the full files locally to inspect the shard manifest. For a custom experiment, pass --config and a JSON file such as `{"seed":128,"price":3800,"leads":45,"win_bps":850,"churn_bps":250,"slots":5,"paths":10000,"months":36}`. Config values override the selected preset. Explicit --size overrides the config. The runner exits successfully on a completed experiment even when targets fail. Inspect checks for Pass, Fail and Untested. Release decisions use the separate [qualification process](ANALYTICS-QUALIFICATION.md).

## The ten engines

| Engine | Model and evidence | Interpretation |
|---|---|---|
| Virtual market | Stream ten encounters per member-year in blocks of up to 50,000 members. Each member maps to a stable provider, organization and payer. Shards bind ordered output columns to digests. | The enterprise case spans 10 million synthetic members, 25,000 providers, 1,000 organizations and ten years. Rows are processed in memory, with aggregates retained. This is a compact event model. |
| Virtual payers | 100 contracts across 30 commercial plans, 50 Medicare Advantage plans and 20 Medicaid programs. Apply authorization and documentation flags, corrective review, denials, appeals and delayed filing. Learn denial rates by plan, segment and flag combination from earlier years and freeze the predictor before the last year. | Synthetic flags are intentionally predictive. These rates cannot estimate real payer behavior or validate clinical AI. |
| Clearinghouses | Replay 100 final-year claims across five simulated routes through X12 assembly and structural parsing, including eligibility, authorization, claim, status and remittance. Exercise malformed envelopes, rejection, resubmission, missing approval and duplicate attempts. | T-mode fixtures exercise the interchange and in-memory delivery logic. The separate dispatch drill exercises the encrypted queue and simulated timeouts. Both need subsequent partner certification. |
| Regulatory | Use the application's receipt state transitions for Risk and Quality. Reject out-of-order events, fail the first attempt and complete a corrected attempt. | Tests acknowledgment order. No official schema, signed external receipt, licensed measure or live submission is inferred. |
| Clinical adjudication | Use the separate 96-member labeled synthetic IQ cohort. Compare selected discovery and integrity signals with hidden simulation labels. Remove supporting signals and compare routing. Recalculate an illustrative visit measure with exclusions. | SIM-Q is fictional. The chart cohort is separate from the market scale test. Review accuracy should be checked before any clinical use. |
| Practice forecast | Simulate 90 days of workload and collections with the market denial rate, staffing, payment delay and appeal assumptions. Use up to 2,000 paths. | Amounts in the practice JSON are cents. Payment lag plus interruption is capped at 90 days. Day-90 cash excludes pending collections. |
| Workload | Generate mixes for 5,000–20,000 virtual users. Model simultaneous queuing with 64 virtual workers and fixed task durations. The optional benchmark separately measures application endpoints. | The virtual burst is a queue calculation. Only the three localhost trials report measured p95. |
| Resilience | Snapshot 60 entries into a second in-memory SQLite database, replay the remaining 40 twice and compare every row. Evaluate a 30-day outage budget, backup interval and restore duration. | Database replay is executed. Downtime, RPO and RTO are scenario inputs. There is no elapsed month of service observation or live cluster failover. |
| Agent evaluation | Run the twelve existing analytical agents against synthetic claims and the chart cohort. Capture status, recommended actions and any mutation of the input workspace. | This checks data preservation and findings in one replay. It does not evaluate external LLM reliability or permit autonomous coding. |
| Autonomous company | Simulate lead conversion, onboarding queues, monthly churn, subscription revenue, staffing, support queues, operating costs and cash. | Values in dollars. Business assumptions are independent from the practice's reimbursements. |

## Acceptance semantics

The scorecard checks all 19 requested thresholds. A scenario passing a threshold demonstrates the model or workload under those inputs only. Included variation is stochastic and conditional on fictional inputs. No success rate is an unconditional business probability.

* First-pass clean measures the absence of a structural defect. Preventable denial means a denial with unresolved documentation or authorization flags. First-pass acceptance does not guarantee payment. A correction percentage is an assumption about the fraction of flagged issues resolved before adjudication. The changed scenario retrains on the corresponding earlier years.
* Posting accuracy compares simulated paid entries with their posted values. Reconciliation tests total posted plus unresolved against allowed cents. Posting faults subtract a cent from affected paid entries. Deadline misses use synthetic plan limits of 30, 45, 60 or 75 days. Duplicate postings and approval control counts come from the replay fixtures.
* Precision and recall apply to a historical frequency predictor with a 0.5 cutoff on the last 100 million events in Enterprise mode. Missing denominators are untested. Eligible automation counts defect-free, unflagged cases that can finish without review. The batch trace verifies ordered range coverage and chained digests. Full raw input retention and independent audit replay remain deployment tasks.
* Measured dashboard, prediction and projection thresholds use the worst of three trials. The benchmark starts the local Go gateway, four Gunicorn workers, SQLite and the projection worker. It reads one cached sandbox workspace in 5,000-request bursts, predicts one claim in 50-request bursts and times a synthetic import through projection. Browser rendering, real identity, concurrent tenants, PostgreSQL and external services are outside that measurement. Missing trials stay untested.
* Commercial results are P10, P50 and P90 for each month. MRR is active customers multiplied by monthly price. Wins enter a limited onboarding queue. Lost customers are sampled from the prior active base. Gross profit deducts hosting, inference and account staff. Operating profit also deducts fixed overhead, acquisition and setup. The model assumes immediate cash collection, unlimited staffing at the selected ratio, three average support requests per account plus four per activation and capacity of 48 per employee each month. Cash can go negative without shutting down the simulation. First target month is conditional on paths hitting the target. Final-month probability differs from ever reaching it.

## Before commercial use

Validate each modeled rate on independently approved practice data. Repeat with real authentication and multiple tenants, observe the production-like cluster for 30 days and perform a documented restore drill. Obtain partner transaction acceptance, independent clinical review and appropriate release evidence. Keep all simulation artifacts outside the production evidence directory.
