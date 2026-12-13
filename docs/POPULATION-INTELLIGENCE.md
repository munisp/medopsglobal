# MedOps IQ Population Intelligence

This release adds population comparisons to the Risk workspace. An administrator with the Risk entitlement can investigate categories absent from the supplied history, review contradictions in recorded categories and open evidence-linked work. The implementation is independent of proprietary iQuartic data and models.

## Exercise the workflow

1. In a fresh sandbox open Risk and choose Load synthetic analysis. Enter an exercise reference. The shortcut builds a 96-member plan using a fictional 3,000-member reference. To use the larger pilot instead, follow the next section in a different empty workspace.
2. Compare the two progress indicators. Historical recapture divides the intersection of current and prior member-category pairs by prior pairs. Population progress divides the same intersection by expected pairs across all strata. Current observations also include new pairs. A low ratio cannot establish a missing diagnosis.
3. Inspect prevalence ranges, the four variation views, reference relationships and holdout calibration. Select Discovery, No historical match or Integrity in the work filter. The latter flags contradictory evidence for an observed category. A member may have multiple signals per retrieval.
4. Open a timeline and Evidence assistant. The interface lists dated evidence pointers and contradictions locally. The configured Ergo, Qwen and Llama routes receive only review type and two evidence flags to rank three allowed checks. Rules handle missing endpoints and disagreement. The task ID, reviewer, revision and structured response are logged. See [AI setup](AI-RELEASE.md).
5. Assign a review. Link a supported diagnosis span from a verified chart for the same service year after confirming identity and category mapping. Have another authorized reviewer accept the link in IQ, submit the finding, then obtain independent review. A changed source holds the evidence. Conflicting or unverified observations require manual resolution. The external identity crosswalk and source mapping remain reviewer responsibilities.
6. An administrator with clinical_reviewer can request and close internal clinical review for eligible reviewed discovery tasks. Do-not-contact blocks new referrals. The application sends no patient message and places no clinical order. Simulate V24/V28 weights and stress changes independently. The sensitivity calculation uses supplied scores only. No graph finding updates diagnoses, RAF, payments, quality measures or filings.

## Generate and replay a larger fictional cohort

Run from the repository root with Python 3.12, the main requirements and optional analytics dependencies. Use new folders outside the repository. The simulation includes unequal visit frequency, provider and network variation, coder errors, correlated categories, longitudinal persistence, enrollment, missing observations, contradictory evidence and known simulated outcomes. All eight SIM labels, scores, costs and signal types are illustrative. No Medicare data, diagnosis mappings or patient documents are used.

```sh
python pop_data.py /tmp/iq-sim --train 25000 --seed 431
python pop_pipeline.py lake /tmp/iq-sim /tmp/iq-lake
python pop_fidelity.py /tmp/iq-sim/train.jsonl /tmp/iq-sim/profile.json
python pop_fidelity.py /tmp/iq-sim/holdout.jsonl /tmp/iq-sim/comparison.json --approved-profile /tmp/iq-sim/profile.json
python pop_challenge.py /tmp/iq-sim
```

Import cohort.json under Population. Approve the synthetic plan with a training reference. In Risk select Import population analysis and upload packet.json. Use a fresh workspace to avoid duplicating the SIM-Plan period. Keep train, calibration, holdout and pilot labels out of the application. The web sandbox accepts marked synthetic analyses only. The live route requires a scoped signed input and rejects SIM categories.

The optional offline challenger uses PyTorch CPU 2.8.0 and scikit-learn 1.8.0. It trains a graph aggregation layer with a temporal transformer and a gradient-boosted classifier. It calibrates each separately, then evaluates on unseen members and computes grouped Shapley contributions for an illustrative pair. Pass --mlflow only with an approved tracking environment and MLflow installed. These challengers are experiments. Promotion requires new independent validation and change control.

The default model computes directional association counts from validated reference categories and typed observations. It uses a smoothed stratum prior, up to three positive association multipliers and a conflict penalty. Held-out calibration maps raw score bands to empirical frequencies. Bands with fewer than 50 examples abstain. The comparator uses category-specific historical frequencies among eligible calibration pairs. Scores are group estimates and association is noncausal. Retrieval selection favors conflicts and then estimated yield per chart cost, subject to a count limit. Review the resulting allocation for unfair exclusions.

## Reproducible engineering results

Seed 431 produced 25,000 reference, 5,000 calibration, 5,000 holdout and 500 pilot members. The 29,108 eligible holdout pairs gave a Brier score of 0.05068 versus 0.09212 for the comparator. Gradient boosting and graph history scored 0.04385 and 0.04422. All three use the same generator. Pilot and holdout measures answer different questions.

The pilot contained 642 prior pairs, 757 current pairs and 350 recaptured pairs against 1,235 expected. This gives 54.52% historical recapture and 28.34% population progress. Fifty prioritized charts produced 26 discovery signals and 47 conflict signals. Simulator labels supported 17 discoveries and 25 conflicts. The example illustrates both yield and false positives. No financial return or real-world accuracy can be inferred.

The approximately 95% prevalence ranges assume independent members and binomial variation, including shared uncertainty within a reference stratum. They omit clustering, repeated testing and unmeasured confounding. The four variation views report observed-to-expected ratios with small groups withheld. They cannot determine causal provider, network, coder or observation bias. Review enrollment comparability, site mix, missingness, measurement differences and uncertainty before interpretation. Synthetic profiles can be compared against approved aggregates with matching definitions using pop_fidelity.py. Coverage and differences are descriptive. They do not establish clinical equivalence or a privacy guarantee.

## Reference and plan separation

See the [CMS limited data request instructions](https://www.cms.gov/data-research/cms-data/data-available-researchers/requesting-limited-data-sets-lds-files). The data custodian must establish authorized purpose, population, years, allowed derived products, privacy review, retention and permitted users before using any actual source. Confirm applicability to the target plan. The software expects normalized inputs and does not download CMS data, authorize commercial reuse, reidentify beneficiaries or map raw Medicare claims by itself.

Use MEDOPS_IQ_AUTHORITY, AUTOMATION_TENANT and IMAGE on isolated runners. Envelopes contain payload and signature as base64 over exact JSON bytes signed with Ed25519 by the external authority. Each packet binds tenant, image, issued and expires dates with at most 90 days of validity. Never place signing keys in the API or job.

1. On the reference host, prepare disjoint train.jsonl, calibration.jsonl and holdout.jsonl. Each row contains an id matching member.key, member with prior/current category arrays, independently validated categories in validated and a context object. Normalize stable pseudonyms before splitting. Supply stratum, network, coder, visits, months, cost in cents, history entries with year, categories and raf in ten-thousandths, and signals with source, target, direction, ref and day. Allowed sources are Rx, Lab, Procedure, Chart and Encounter. Direction is support or conflict. References must be opaque. Select sufficiently populated matched strata and separately validate enrollment exposure. No patient text is needed.
2. Provide signed scope.json with kind population-source, approved true, rights matching the Risk benchmark rights digest, owner, reviewer, codes, year, source, segment and versions. Run python pop_pipeline.py reference INPUT OUTPUT. The output is a draft. Verify permitted use of every aggregate, all small cells and complementary disclosures, code mappings, bias and calibration. Apply additional suppression or pooling upstream as necessary. Data custodians must verify the source files against their approved manifest before execution. Release only approved signed aggregates as reference.json.
3. Inside the plan boundary supply reference.json, cohort.json in MedOps plan input format, context.json keyed by member, and selection.json with threshold (0.01–1) and budget (number of charts). Run python pop_pipeline.py prepare INPUT OUTPUT. Independently verify validation results, source identity, cohort digest, rights and approved threshold. Complete owner, reviewer, validation_reference and approved before signing the population-intelligence envelope. Import it against the reviewed cohort in Risk. Active Risk product evidence and separate review are required. Renewal accepts the identical analysis with renewed credentials. Use a new plan period for changed evidence.
4. Test expiry, rollback and changed evidence. Preserve previous work and keep unverified decisions on hold. Interactive ingestion has plan limits of 1,000 members, 100,000 member-category combinations and request size limits. Do not assume nationwide processing capacity. The offline builder tracks distinct keys in memory. Qualify scale, partition strategy, independent labels, temporal holdout, provider-level error and ingestion cost before a live rollout.

## Deployment and portfolio

Revenue retains the original claim. Integrity owns chart verification. IQ links evidence and controls product qualification. Population Intelligence supplies the Risk review queue. Quality retains its independent coded event, exclusion and measure review process. Keep regulated handoffs separate from intelligence tasks.

The API uses the existing Go gateway, Python services, PostgreSQL transaction and idempotency checks. The event outbox projects revision, event, workspace hash and action metadata to configured Kafka, Dapr and other sinks through existing workers. The existing Flink SQL can count the new actions. No financial journal is created by these workflows. Existing Rust billing rules and TigerBeetle remain independent. Redis, OpenSearch, Fluvio, Temporal and gateway deployment settings remain optional platform infrastructure.

The synthetic lake job writes Delta and Parquet with DataFusion aggregate queries. Optional lake/population.spark.sql and lake/population.cypher support Spark and Neo4j import in separate approved environments. They require operator provisioning. Existing Ray and Sedona geography jobs are separate. The production-scale distributed graph and external model serving infrastructure require their own capacity and data governance qualification.

For Kubernetes, set populationJob.mode to reference, prepare or lake, distinct inputClaim and outputClaim names, and a unique lowercase run label. Non-lake modes require an image digest and settingsSecret with public verification settings. The job has read-only input, no signing key, a separate output and no service account token. Mount only the data authorized for that job. Use separate releases or clusters for the two data boundaries and enforce storage, namespace and network policies externally. Leave mode empty to disable. Test with python chart_check.py.

Run make build test lake and python browser_check.py. The core tests use synthetic inputs and mock external services. A staging sign-off still needs actual data rights, customer and clinician approval, approved model endpoints, representative holdout, real capacity testing and the platform gates in [the release guide](LAUNCH.md).
