# MedOps IQ Simulation Lab validation

**Decision** — Continue to a supervised, offline pilot. Keep release approval disabled. The [combined report](simulation-validation.json) contains 19 passing synthetic or local checks. The original [baseline and intervention results](simulation-lab-results.json) remain available. No customer, regulator, payer or live identity provider participated.

## What changed

In Lab, choose **Eligibility screening**, run the scenario and expand **Longitudinal chart examples**. Compare with **Preflight review**, then lower signal coverage. Coverage zero restores the original random residual model. Compare the two predictors *within* a screening run for a paired comparison.

The screening scenario corrects 60% of documentation and authorization flags. It assumes up to 25 mismatches per 10,000 visits, complete detection and an 80% denial probability for a mismatch on otherwise clear claims. We lower the remaining random risk to approximately preserve aggregate risk, rounding to whole basis points. The secondary predictor learns from prior years of clear claims. Predictions freeze before the final year. The 100 million validation claims come from the same simulated member population across years. A new practice could behave differently.

| Final-year measure | Without signal | With signal |
|---|---:|---:|
| Recall | 88.45% | 96.16% |
| Precision | 97.17% | 95.52% |
| Missed denials | 293,027 | 97,412 |

Verify exact counts in the report under payer and payer.comparison. The screening scenario routes observed discrepancies for review. Predicting a denial does not recover revenue. Before adoption, measure timestamped pre-filing discrepancies, false alerts, staff time and appeal outcomes by payer on later claims. Recheck with unavailable eligibility responses and previously unseen practices.

### Clinical review

The new timeline joins synthetic annual summaries, dated signals and illustrative visits. Discovery requires support from two distinct sources without conflict for priority. Integrity prioritizes conflict without prior history or support. Labels are used only to score results. In ten separate generated cohorts of 500 members each, 439 of 711 findings agreed with simulated labels. The priority queue covered 391 findings with 358 agreements (91.56%). The remaining 320 contained 81 agreements and still need review. Do not suppress deferred findings or automate coding from these results. Have independent reviewers adjudicate both groups, including missed findings in unflagged charts.

### Performance and recovery

Each batch below includes three local trials. Values are the worst recorded milliseconds per batch. All had zero request errors. The final report includes the last batch, with a separate enterprise simulation supplying the other 16 checks.

| Configuration | Dashboard p95 | Prediction p95 | Projection |
|---|---:|---:|---:|
| Shared workers and generator | 1851 | 1746 | 2440 |
| Shared workers, separate action generator | 1897 | 1739 | 2385 |
| Separate workers, one dashboard generator | 2151 | 274 | 583 |
| Separate workers, two dashboard generators | 1074 | 153 | 970 |
| Same configuration repeated | 1167 | 179 | 997 |

The generator signs temporary local identities and exercises the application command handler with 5,000 concurrent dashboard users across five tenants, 50 overlapping predictions and a note update for a sixth tenant. It waits for the SQLite projection. It connects directly to two Gunicorn pools. The Go gateway was smoke tested separately. The starter routes POST /command to two dedicated workers on loopback port 8098. Check memory headroom before rollout. Set IQ_ACTION_WORKERS to tune or IQ_ACTION_POOL=0 to roll back. Repeat behind real OIDC and ingress with PostgreSQL, representative roles and sustained traffic.

The separate PostgreSQL 16 rehearsal stopped the primary immediately and manually promoted a synchronous local replica. All 2,000 committed records matched by count, total and ordered checksum. The next write succeeded after 0.2393 seconds. This excludes failure detection, fencing, client reconnection and geographic latency. The availability and recovery fields in the 19 checks still use scenario inputs. Repeat with automated failover and restore from independent backups in the intended deployment.

## Reproduce

Use the [Lab setup](SIMULATION-LAB.md), a non-root account, psycopg, PostgreSQL 16 server binaries on PATH and unused loopback ports 15401 and 15402. Supply an authorized pinned MY 2026 IDSS archive. Run sequentially on an isolated host with sufficient file descriptors. Check each exit status. Keep all inputs and outputs outside the production evidence directory.

```sh
export PYTHONPATH=.
python simulation_lab.py screen.json --size Enterprise --preset "Eligibility screening" --idss "$IDSS_ARCHIVE"
python checks/lab_concurrency.py > mixed.json
python checks/lab_failover.py > drill.json
python checks/lab_validation.py screen.json mixed.json drill.json > combined.json
python -m unittest -v test_lab_validation test_simulation_lab
```

The first command deliberately leaves three HTTP checks untested. The last report verifies the enterprise digest and claims totals before adding separately measured local latency results. It exits 2 for missed targets or failed recovery. The six IDSS product templates rendered synthetic zero values against their pinned schemas. This checks XML compatibility only. Licensed measure logic, independent audit, submission permission and accepted receipts remain external.

## Pilot input contracts

Use only approved, de-identified inputs in a controlled environment. Web runs remain synthetic. Local reports can include commercially sensitive aggregates and group names. Never commit pilot inputs or outputs.

* Run `python simulation_lab.py pilot.json --evidence references.json` with one or more of the keys below. See the executable examples in [test_lab_validation.py](../test_lab_validation.py). The report includes a digest of the supplied reference object.
* **sales** holds 12 or more consecutive closed monthly objects with month (YYYY-MM), leads, wins, lost, opening, activated, closing, mrr and acquisition. Use whole dollars and reconcile customer counts. The first 75% fit rates, the remainder measure mean absolute errors for wins and losses. A full-history refit overrides leads, win_bps, churn_bps, customers, price and cac for the forecast. Validate realized cash and onboarding delays separately.
* **periods** holds at least six nonoverlapping 90-day windows in order with start (ISO date), assumptions matching analytic_lab.demo()["twin"], net_cents and ending_backlog. Earlier windows estimate offsets. Later windows screen each offset for increased error. Only accepted offsets adjust the day-90 forecast. Use another untouched period to estimate generalization.
* **payer** holds route alias, guide, case, expected and observed for each row. Supply approval, negative and each case in certification.TESTS per participating guide. Outcomes are Accepted, Rejected or Review. Coverage is among supplied route and guide pairs only. To verify the full configured route separately use `--payer-acceptance /approved/folder` and the [payer matrix](PAYER-ACCEPTANCE.md). File hashes and dates cannot establish the authenticity of a partner's decision.
* **clinical** holds unique pseudonymous member, group, boolean outcome and prediction and reference probabilities. Each group needs at least 100 observations with at least 11 per outcome. Review aggregate Brier scores and calibration error before changing triage policy.
* Run `python checks/lab_uptime.py minutes.jsonl` on 43,200 contiguous UTC minutes from external monitoring. Each line has exactly three integers, for example `{"minute":1767225600,"core_down":0,"analytics_down":1}`. The first timestamp is Unix seconds at midnight UTC. Downtime is seconds in that minute. Missing, repeated, future or unordered intervals invalidate the window. Maximum whole-second budgets are 259 for core and 1,296 for analytics. This checks completeness and arithmetic. Monitoring provenance and deployment scope require independent verification.
