# MedOps IQ advanced analytics

[Outcome preparation, masked federation and production evidence](ANALYTICS-QUALIFICATION.md) supersedes the original live input instructions below.

This release is a pilot candidate. An administrator with Revenue access can open **Command**, select an agent, review the underlying measures, compare two operating scenarios and record an internal decision. Risk and Integrity data appear only for subscribed workspaces. In the local demo, first import the synthetic cohort from Risk to include population evidence.

## Operating the application

Build with `make build` and install requirements.txt and optional.txt. Start the application using `sh start.sh` and run `python main.py analytics` as a separate process sharing the database. Open http://127.0.0.1:8111 in demo mode. Use synthetic inputs only in this mode.

The production Helm profile enables analyticsWorker. Every workspace change through main.change queues the latest revision in the same database transaction. Workers poll at one-second intervals, lease jobs for 60 seconds, process up to 20 tenants per pass and retry failures with capped backoff. Intermediate revisions can coalesce. A read can also rebuild a missing or outdated snapshot. Without the worker, refresh is on demand. For incident response, inspect analytical_jobs for aged queued timestamps, failures and expired leases. Check worker logs and signed inputs before restarting. Disable the worker through Helm if needed. Remove the signed inputs to suspend dependent models and simulations.

GET /command returns the current snapshot and dispositions. The application checks access on every request and can serve a tenant and configuration specific projection for 350 ms. POST /command accepts the returned run and an action. Use predict with a claim id, ask with a question, simulate with changes and rate, or review with agent, decision and reference. Stale runs and duplicate dispositions return 409. Refresh before retrying. Review accepts Acknowledged or Escalated and an internal ticket reference. Escalation records a decision here. External ticket delivery remains a separate workflow.

Analytical views retain the latest result. Analytical audit stores a digest for each agent, the review decision or scenario inputs and median change. Analytical models stores daily governance metrics by configuration. Preserve input versions and historical source revisions separately for exact replay. Apply the same restricted access and retention controls as the source workspace.

## Feature coverage

| Priority | Function | Implemented behavior and boundary |
|---|---|---|
| P0 1 | Adaptive prediction | Population scoring chooses graph, claims or hold based on signal density and validation. Retraining and promotion require review. |
| P0 2 | Data quality | Exclude duplicate, misdated, unassigned or unreconciled claims from scoring. Count held plans. |
| P0 3 | Monitoring | Compare evidence density with training and compare payment loss to validation and recent baselines. Persist model status. |
| P0 4 | Chart allocation | Select unique charts by a mandatory conflict floor, then weighted benefit per cent within slot and cost limits. This greedy method has no global optimality guarantee. |
| P0 5 | Population scale | Stream sorted Parquet by annual row group and emit member denial risk. Interactive clinical review remains partitioned at 100,000 member-category pairs per analysis. |
| P0 6 | Explanations | Inspect payment log-odds contributions, population evidence links, source years and fallback routes. |
| P0 7 | Longitudinal evidence | Combine history, current records, support and contradiction signals, source diversity and verification status. |
| P0 8 | Event intelligence | Database queue, retry, stale revision detection and on-demand reads. Dashboard refresh is explicit. |
| P0 9 | Validation | Separate training, calibration and holdout cohorts, a temporal batch holdout and standalone payment evaluation. Independent external validation remains open. |
| P0 10 | Payment integrity | Rank possible payment conflicts using a versioned five-coefficient logistic model with review thresholds. |
| P1 11 | Intervention analysis | Difference in differences, approximate 95% interval and placebo pretrend check. Interpret only with comparable independent groups and defensible parallel trends. |
| P1 12 | Healthcare digital twin | Simulate operations and cash from workspace backlog and supplied assumptions. The separate cohort model projects aggregate transitions only. |
| P1 13 | Geographic access | Match aggregate demand to capacity by straight-line distance and radius. Does not measure road travel time. |
| P1 14 | Contract scenarios | Change payer rates by up to 50% in either direction and recompute expected collected margin. |
| P1 15 | Benchmarking | Compare specialty collections against supplied peers. Suppress small live comparison groups. |
| P1 16 | Conversational analytics | Route recognized terms to an agent through model consensus or deterministic fallback. Answers use computed summaries and actions. No arbitrary query execution. |
| P1 17 | Driver analysis | Rank changes by payer, reason and specialty over consecutive 30-day periods. Verify volumes and possible confounding before attributing causes. |
| P1 18 | Federated learning | Local gradient updates and sample-weighted aggregation across at least three distinct site labels. Signed, masked updates use operator-managed exchange. |
| P1 19 | Payment relationships | Link claims via shared payer and unreversed remittance references. Shared references can be legitimate. |
| P1 20 | Executive oversight | Web dashboard with drill-down, review filters, scenario charts and run-specific dispositions. |

The 12 agents are Data quality, Model governance, Revenue, Denials, Population, Coding integrity, Clinical evidence, Contract intelligence, Quality, Geospatial, Workforce and Executive. They run in dependency order. They autonomously analyze and flag work. They cannot change diagnoses, submit claims, transfer money or contact patients.

## Configuration and model release

Use the release approval process in [AI-RELEASE.md](AI-RELEASE.md). Mount the same read-only advisorClaim on the API and worker. Set advisorSecret with MEDOPS_RELEASE_PUBLIC and configure iqAuthority. The file MEDOPS_AI_DIR/command-inputs.json contains base64 payload and signature fields. Sign the exact UTF-8 JSON payload bytes with the release Ed25519 key. The payload requires kind command-inputs, tenant, deployed image, issued and expires dates within a 90-day window, distinct owner and reviewer, approved true and data. The file is tenant-bound. Use separate mounts per tenant for distinct configurations. Never promote example values or synthetic weights.

Use `python -c 'import analytic_lab,json; print(json.dumps(analytic_lab.demo(),indent=2))'` to inspect the complete synthetic data shape locally. Each optional section drives a separate part of the analysis.

* twin uses integer staff, daily_capacity per person, inflow per day, backlog, denial_bps, appeal_bps, allowed and cost per case in cents, salary per person-day in cents and lag in days. Set use_workspace_backlog at the data root to true to count valid open cases. Otherwise supply backlog. Each run simulates 300 paths for 90 days with Poisson arrivals and binomial denials and appeals. Recovered claims take an additional 30 days. The 10th, 50th and 90th percentiles describe these assumptions. Compare actual receipts, queue age and staffing to forecast before relying on the output.
* contracts uses volume, allowed and cost in cents and collection_bps. peers contains specialty, n, paid and billed. access contains radius in km, sites and cells as latitude, longitude and count triples. Supply coarse aggregate cells only. impact requires unit, boolean treated and earlier, before and after rates. fleet can hold the reviewed fleet.json aggregate.
* For chart selection add a policy object to selection.json before preparing and signing the population packet. Example values are conflict_minimum 5, cost_cents 200000 and discovery_percent 65. The existing budget caps charts. Infeasible mandatory coverage fails preparation.
* For synthetic experiments run `python analytic_lab.py local input.json update.json` at each participating site. Supply site, base (initially five zeros) and rows with reason, amount, paid, optional proof and boolean confirmed. Use reviewed payment conflicts, amounts in cents and features available at prediction time. Run `python analytic_lab.py aggregate round.json model.json` with base and updates. Reuse the resulting weights as the next base. Validate on untouched outcomes using `python analytic_lab.py validate validation.json metrics.json` with weights and rows. Populate federation with the aggregate output, validation and a separate monitor report from recent labels. The live model requires both loss comparisons to beat their respective baselines. Validate cohort independence and label provenance before signing. Sites manage transport, authentication and consent externally. Aggregation alone provides neither secure aggregation nor differential privacy.

## Reproducing the measurements

Use separate fresh output paths. Keep the application ports free for the loopback benchmark. The scale exercise wrote roughly 3 GB of compressed input and scores.

```sh
make build test lake
python pop_data.py /tmp/iq-validation --train 25000
PYTHONPATH=. python checks/evidence_stress.py /tmp/iq-validation
python fleet.py /tmp/iq-ten-year --generate 10000000
python -m pip install -r checks/analytics-requirements.txt
python checks/analytics_load.py
```

The load harness returns 2 on a missed threshold. It times client requests including JSON decoding. It uses a fresh SQLite demo database, Go proxy, four Gunicorn workers with four threads each, a background worker and one sandbox identity. The 5,000-request burst reads a precomputed snapshot with caching. The event interval spans a synthetic import request through database projection. The 50 predictions exercise a single payment model and claim. Results exclude external identity, payer, cloud network, managed database and browser rendering costs.

The [measurement record](analytics-benchmark.json) separates tuning trials from release repetitions. Batch input has only five fields and ten claims per member-year. The last year is withheld from training. The annual member sets must match and shards must have disjoint ordered IDs. The hourly rate extrapolates a single scan. Monetary reconciliation is an arithmetic check of these inputs. Neither that check nor simulated model performance establishes payer accuracy.

Before production, repeat with production-shaped data, authenticated independent tenants, PostgreSQL, cluster failover, mixed reads and writes, signed live inputs and deployment telemetry. Require sustained latency and error compliance, independent clinical review, subgroup calibration, reconciliation with source ledgers and measured uptime over the agreed observation window. Synthetic tests cannot establish those outcomes.
