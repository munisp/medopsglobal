# MedOps IQ implementation audit and release evidence

Scope includes the twenty items in [Advanced analytics](ADVANCED-ANALYTICS.md) and the eleven subsequent production recommendations. This review covers MedOps Global. No live deployment, patient processing, external filings or partner enrollment occurred. A passed software check is evidence of the tested behavior only.

| Recommendation | Software available | Remaining proof |
|---|---|---|
| Real-world clinical validation | iq_outcomes.comparison compares paired model and reference scores per group. iq_qualification covers Integrity, Risk and Quality. | Independent adjudication, signed review and performance by agreed population |
| National Medicare benchmarking | Sorted claim scoring, population pipeline, cohort comparisons and data-rights evidence | Approved Medicare extract, year, population coverage, data agreement and reconciled national results |
| Authenticated multi-tenant performance | Concurrent-user observation aggregation and release thresholds | Run in an isolated approved production-like cluster with real identity flows and representative workloads |
| Independent coding and risk review | Signed IQ product verification, held-out evaluation and clinical review reference | Independent coding specialist and actuarial decisions |
| Sustained availability and disaster recovery | Thirty-day telemetry assessment plus existing backup, restore and ledger checks | Independently observed operations, infrastructure failover drill and recorded recovery evidence |
| Live payer and clearinghouse certification | [Route tests and artifacts](PAYER-ACCEPTANCE.md), [submission controls](REGULATORY.md) and [launch checks](LAUNCH.md) | Each partner's authorized test cases, enrollments, acknowledgments and production approval |
| Distributed federation | Separate site and coordinator commands, pairwise masking and signature verification | Participating sites, approved key provisioning and transport, protocol review, real monitored training round |
| National peer comparisons | Specialty aggregation across distinct organizations with low-volume suppression | Licensed peer input, sampling and regional representativeness review |
| Digital twin calibration | Chronological fit and later evaluation of 90-day cash and backlog offsets | Practice forecasts as originally issued, actual balances and independent holdout review |
| Payment network investigation | Transitive same-payer connections across posted references, traces and supplied deposit keys. Verified 835 allocation persists a digest of the trace and origin. Reversed postings drop out. | Historical coverage of payment identifiers, partner-specific mapping and reviewed investigation outcomes |
| Clinical progression | Aggregate transition matrix with a separate holdout and a one-to-twelve-period projection in Command | Clinical state definitions, follow-up completeness, independent validation and approval. Individual disease forecasts are outside scope. |

## Prepare outcomes

Run these commands in the approved environment outside source control. Keep the raw inputs local. The tools create new files and do not sign or submit them.

```sh
python iq_outcomes.py input.json aggregates.json
PYTHONPATH=. python checks/analytics_observations.py observations.jsonl runs.json
python analytics_acceptance.py
MEDOPS_FULL_EXPERIENCE=enabled python launch.py check "$ACCEPTANCE" --online
```

The last command belongs on the authorized release runner after evidence assembly. It invokes existing live verification. The full-experience option adds analytics acceptance to commissioning. The standalone acceptance command exits 2 on missing or failed evidence. A successful result permits release review only.

The outcome input is a JSON object with the following fields.

* **twin** contains the operating parameters in [Advanced analytics](ADVANCED-ANALYTICS.md). **periods** contains at least six non-overlapping 90-day observations in chronological order. Each row has ISO start, assumptions known on that date, net_cents and ending_backlog. The first half estimates mean residuals. The second half measures mean absolute error. Each accepted offset applies only to the day-90 endpoint, including comparisons that reuse that offset. The full release requires both offsets to perform at least as well as the original forecast. This is a bias correction. It does not refit individual arrival, staffing or payment assumptions.
* **peers** contains one row per organization and specialty with organization alias, specialty, n, billed and paid in cents. Use mutually exclusive claims, exclude the target practice, align periods and document the population. Outputs require three distinct organizations and eleven observations. That threshold alone cannot establish national coverage.
* **validation** holds one prediction per distinct pseudonymous member with group, prediction, reference and boolean outcome. Separate data preparation must ensure these are adjudicated records outside training. Both probabilities must be on the same scale. The release comparison requires lower Brier loss in every supplied group. Review group coverage and calibration error independently.
* **transitions** contains one row per unique member with split set to train or holdout, initial and next state names and a common interval in days. The train and holdout IDs must be disjoint. Use two to twelve states, at least fifty training members per starting state and at least eleven for each observed transition. A zero count is treated as impossible. Review that assumption and any missing follow-up before use. Supply **initial** as a map of state names to aggregate counts of at least eleven. Projection requires at least 100 holdout members and smaller multiclass Brier loss than marginal frequencies. The model assumes constant transition probabilities and a closed cohort. Expected values are group estimates, including potentially small modeled counts. Keep results within authorized workspaces.
* Use **Command → Cohort progression** in a Risk-enabled administrator workspace or POST /command with action project, the current run and an integer steps between 1 and 12. Reviews do not change charts. FHIR EOB intake stores a digest when a provider reference is available. Payment groups indicate shared transactions and can represent legitimate bulk payments.

## Site-coordinated training

Use an agreed manifest containing tenant, model set to payment-conflict-logit-v1, base (five coefficients), nonce (fresh 32 random bytes in standard base64) and sites. Each unique site alias maps to exchange and verify, the site's X25519 and Ed25519 public keys encoded as base64 of 32 raw bytes. Independently authenticate the roster and compare manifest digests at each site. Each site provisions its own protected file with exchange and sign private material in the same raw encoding. Use dedicated ephemeral exchange keys and a fresh manifest for every round. Never reuse the same mask for different data. Do not transmit the private file.

```sh
python iq_federation.py mask manifest.json local-rows.json contribution.json --site SITE_ALIAS --keys "$PRIVATE_SITE_FILE"
python iq_federation.py combine manifest.json contributions.json aggregate.json
```

The first command runs separately at each site with local rows in the format for analytic_lab.local. The second runs at the coordinator with a packets array of the signed contributions. Every listed site must participate. Missing sites, duplicated identities, changed rounds and failed signatures stop aggregation. Quantized weighted gradients use pairwise cancelling masks. The coordinator sees site identities, sample counts and the combined result. The design assumes an agreed roster and non-colluding participants. It does not prevent malicious updates, collusion, differencing across rounds or disclosure through the final model. It has no differential privacy guarantee, automated network transport or dropout recovery. Obtain an independent protocol assessment before use with protected data. The original plain aggregator is reserved for experiments.

## Evidence contract

Use the same signed, tenant-bound and image-bound JSON envelopes as command-inputs in [Advanced analytics](ADVANCED-ANALYTICS.md). Store both envelopes in MEDOPS_AI_DIR on the release runner. The reviewer must authorize the exact files. Do not use example references or mark simulated results as production evidence.

1. Merge aggregates.json into command-inputs data. Add federation from aggregate.json with validation and monitor reports from separate adjudicated cohorts. Keep the applicable contracts, impact, access and fleet sections. Only an approved live configuration explicitly declaring synthetic false is used in deployed mode. Older live inputs must be reviewed and reissued. The masked protocol is required for live payment predictions.
2. The analytics-acceptance data contains inputs equal to cms_v28.digest of the exact command-inputs data, synthetic false, authenticated true and failover_verified true. Supply real review references under clinical_review, data_rights, national_benchmark, federation_review and independent_holdout. The signed assertions are organizational attestations. The application cannot verify the truth of a ticket or the provenance of a dataset by itself.
3. Supply end as the current or previous UTC date and days as 30 chronological rows ending on that date. Each row has date, observed_seconds equal to 86400, core_down and analytics_down in seconds. Maximum total downtime is 259.2 seconds for core services and 1,296 seconds for analytics. Use a complete external observation window.
4. Supply runs from the observation command. Each source JSON line contains run, opaque tenant and user aliases, authenticated, ok, operation (dashboard, predict or write), integer start_ms and end_ms on an aligned clock and projected_ms for writes. Concurrency counts distinct tenant-user pairs with overlapping dashboard requests. Each of three distinct runs requires 5,000 concurrent users, multiple tenants at peak, at least 50 predictions, writes, zero errors, dashboard p95 under 2 seconds, prediction p95 under 500 ms and maximum write-to-projection latency under 5 seconds. Use the full event stream including failures. Observation processing is offline and does not generate load.

These checks run during commissioning. They supplement the existing payer, clinical, application and platform release process. They do not disable a running deployment if evidence later expires. Schedule independent rechecks and apply the operating pause procedure when evidence expires or a target fails.
