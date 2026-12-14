# MedOps IQ launch handoff

**Current decision — controlled engineering rehearsal only.** The three workstreams can proceed concurrently. Keep patient outreach, coding updates, claims, regulatory submission, subscription charging and commercial certification claims disabled. A release decision belongs to the named sponsor and control owners.

## Decisions and evidence to collect

Supply organization names, role names, approved workspace references, environment aliases and secret **names** only. Keep keys, account details, tokens, charts and enrollment identifiers in the authorized systems. The pilot owner records dates, owners and evidence references in the controlled workspace.

| Workstream | Decision owner | First dependency | Evidence to exit the workstream |
|---|---|---|---|
| Commercial | Executive sponsor and payer quality director | Select the legal contracting entity, plan, product and study year. Approve scope, costs, privacy terms and outreach recipients. | Countersigned pilot agreement, authorized cohort and crosswalk, matched baseline, measured review time, dispute review, and a written expand or stop decision |
| Clinical | Independent medical director and statistician | Approve the protocol, adjudication process, conflict checks and primary and replication panels | Independent reviews, adjudications, exceptions, subgroup analysis, replication and signed clinical decision |
| Certification | Licensing lead and legal signatory | Confirm intended commercial use, permitted measures, measurement year, product lines, licensed materials, testing route and authorized auditor | Official result and applicable award with covered release, scope and dates. Record plan audit separately |
| Regulatory | Plan's authorized submitter | Confirm whether reporting is in scope, approved test channel and payer enrollment status | Permission, real end-to-end test and acknowledgement chain for each approved route |
| Platform | Platform lead, security lead and data custodian | Identify funded cluster, regions, namespace, database, recovery tier, registry image, issuer, Medplum project and secrets manager | Independent security review, access revocation drill, multi-zone service and database failover, measured recovery, sustained load and operational sign-off |
| Financial and mobile | Finance lead and app publisher | Identify processor, bank export format, sandbox, publisher accounts and device owners | Reconciled sandbox settlement including exceptions, device and accessibility testing, signed release candidate |

## 1. Commercial validation

Use the [six-week protocol and draft outreach](IQ-PILOT.md). The proposed first retrospective study covers a single Medicare Advantage diabetic eye exam gap workflow. Confirm an authorized year and permitted definition before using plan data. A suggested plan is a prospect until its sponsor accepts. Budget for both independent panels, adjudication, data preparation, security review and licensing.

1. Before review, freeze one payer baseline classification for every member key. Use the same eligible population, target, time window, labels and cost boundary for both workflows. Add the canonical digest of the member-to-label map as baseline in the steward-signed iq-source-v1 payload. Generate intake approval after that addition. Never show baseline decisions to readers.
2. Freeze timing and expense assumptions in the sponsor protocol. Have the plan time both workflows separately. Include quality assurance and exceptions. Do not substitute elapsed calendar time or modeled seconds for measured staff time.
3. After acceptance, the steward signs an iq-pilot-v1 payload with kind, tenant, study, day, baseline, baseline_seconds, iq_seconds, hourly_cents and pilot_fee_cents. Use total seconds for this cohort, an integer loaded labor rate in USD cents per hour and the fee for the same cohort. Use the Ed25519 envelope in [the release register](IQ-RELEASE.md).
4. Sponsor or compliance uploads the packet in Pilot performance or posts id, revision and packet to /pilot. The service checks the active intake, role, audit chain, minimum 300 cases and adjudicated results. A changed baseline or stopped study fails. Repeat independently for the second panel. Compare both through /replication.
5. Review errors introduced alongside errors corrected. Review time difference times hourly cost, less fee, estimates direct labor value only. Negative estimates remain visible. Reconcile actual invoices and downstream costs separately. The reviewer must examine sampling uncertainty, case mix, error severity and operational impact before expansion.

## 2. Clinical data and certification

The offline commands use IQ_TENANT, IQ_CONTRACT_END, IMAGE, MEDOPS_IQ_AUTHORITY and IQ_STEWARD_KEY. Use trusted public verification keys only. IMAGE must identify the deployed build. The authorization envelope covers kind, tenant, image, issued, exclusive expires within 30 days, and permission (the digest of the signed use approval). Sign external artifacts separately with the steward key. Never commit the resulting bundles. Use a restricted execution environment and encrypted storage.

### Scheduled Medplum snapshots

The feeder processes a steward-selected full snapshot of coded Observation events. It does not discover unrestricted charts. The current mapping covers occurrence-based events. Do not use the mapping for numeric threshold logic, absent evidence, or clinical interpretation without additional validated logic.

* Set feed.enabled, feed.sourceClaim, feed.stagingClaim and feed.readerSecret on the hardened payer chart. Use separate source and writable staging volumes with POSIX hard-link support. The default schedule runs hourly at minute 15 UTC. The dedicated reader Secret carries the two public keys and IQ_MEDPLUM_PROJECT, IQ_MEDPLUM_ORIGIN, IQ_MEDPLUM_CLIENT and IQ_MEDPLUM_SECRET. Grant read-only Observation access in a dedicated project. Verify project restrictions, telemetry policy, retention and authorized egress.
* Publish bundle.json atomically in the restricted source volume. The document field uses the plan_pipeline structure with observations empty. The manifest field is a steward envelope containing kind iq-observations-v1, tenant, origin without a trailing slash, project, input (digest of document), positive sequence starting at 1, and observations. Each row specifies id, version, fingerprint of the exact FHIR resource, patient (FHIR ID), member (plan surrogate), system, code and event. The authorization field is a signed iq-feed-v1 envelope with manifest set to the digest of the decoded manifest.
* Run python payer_intake.py feed /incoming/bundle.json /staged for one restricted rehearsal. Mismatched resources block the snapshot. Repeated identical sequences are safe. Changed content requires the next sequence. A new sequence requires a new full authorization. Inspect the immutable numbered output and verify completeness upstream. The steward must authorize the new cohort through the regular intake process. Previously reviewed charts are never silently rewritten.
* Monitor failed Jobs and missing or late snapshots. Revoke the reader and suspend the CronJob when permission ends. Maintain the crosswalk outside IQ. Staging still contains sensitive pseudonymous data.

### Measure comparison

Run python payer_intake.py deck /protected/deck.json /protected/result.json with a new output path. The bundle contains document, authorization and reference. The document is the normalized coded-event input. The signed iq-deck-v1 authorization adds year, segment, input, rules and reference. Those last three are digests of the document, its rules array and the decoded expected-results payload. The steward-signed iq-expected-v1 reference includes tenant, input and results. Results must cover every member and measure with Met, Gap, Excluded or Outside. Input and expected results must come from separately controlled sources.

Exit 0 means the compared values matched. Exit 2 indicates a discrepancy with a retained aggregate confusion matrix. An invalid input or permission blocks processing. Reconcile every discrepancy with the independent reviewer. This tests the existing event-count engine only. Do not infer native support for every measure, an official test pass or external certification. Confirm the [NCQA certification route](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/measure-certification/) and licensing before commercial use. The existing regulatory Quality adapter targets MY 2026. MY 2027 certification planning does not establish MY 2027 reporting support.

## 3. Cloud-agnostic deployment

Use a controlled runner with the repository dependencies, PyYAML, Helm 3 and kubectl. Provide an existing dedicated namespace, three schedulable zones, HA PostgreSQL, backups, ingress, TLS, egress controls and approved secrets. Follow [the payer deployment guide](IQ-PAYER.md). Set hardened to true, replicas to at least 3 and quote contractEnd as YYYY-MM-DD. Use a digest-pinned image. Store only Secret references in the values file.

Run the following from the repository root in the authorized environment. The commands use operator-provided variables. Verify the namespace UID with the platform owner. The preflight uses server dry-run and requires appropriate Kubernetes access.

```bash
export PYTHONPATH=.
target=(--context "$CONTEXT" --namespace "$NS" --namespace-uid "$NS_UID"
        --release "$RELEASE" --tenant "$TENANT" --image "$IMAGE" --values "$VALUES")
python checks/payer_cluster.py preflight "${target[@]}"
```

Retain the deployment_digest with the change record. Review the rendered configuration, contract dates, image provenance and approval before deployment. The digest detects drift and does not confer authorization. From the same approved checkout and environment, the authorized operator can run the following.

```bash
python checks/payer_cluster.py deploy "${target[@]}" --approved-config "$DEPLOYMENT_DIGEST"
python checks/payer_cluster.py verify "${target[@]}"
```

Helm uses an atomic upgrade and waits for rollout. The subsequent independent check inspects deployment generation, readiness, disruption budget, tenant, build and actual node zones. If this separate check fails, hold traffic, inspect placement and perform an approved rollback. Post-check failure alone does not trigger Helm rollback. Exercise node and zone failure, database failover and isolated point-in-time restore before production. Compare payer_audit snapshots against protected recovery checkpoints. Run authenticated workloads on the actual ingress. The 250 ms dashboard objective remains open.

Use the iq-preview and iq-production EAS build profiles for the payer companion with separate signing and distribution approval. Validate physical devices, accessibility, session lock, redirects, revocation and upgrade behavior. An exported JavaScript bundle is not a signed store build.
