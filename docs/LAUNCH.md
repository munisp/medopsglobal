# MedOps Global and IQ | Production handoff

## Decisions for the sponsor

Use project aliases and nonsecret environment references only. Keep access keys, provider and enrollment identifiers, medical records, signed agreements and customer data in the designated protected environments. No patient or financial activity is authorized by completing this checklist.

| Decision | Proposed starting point | Sponsor or partner supplies |
|---|---|---|
| Pilot | One US outpatient PT or orthopedic practice, one payer product, Revenue + Integrity, supervised review | Practice alias, state, payer product, EHR vendor, business owner, contracted scope and clinical reviewer |
| Clearinghouse | Existing Stedi adapter with eligibility, status, professional claims and remittance | Trading partner selection, named enrollment contact, test workspace and evidence location, authorized billing identity, enrollment, ERA and EFT status |
| Hosting | Isolated US Kubernetes environment per practice and payer route | Approved cloud and region, nonsecret project or cluster alias, registry, domain, identity provider, secret manager and operations owner |
| Governance | Independent clinical, release, monitoring and privacy review | Accountable owners, applicable agreements and data-use rights, review tickets, incident contact and release authority |
| Commercial | Existing Stripe tier schedule | Confirm standard or hybrid pricing, enabled products, merchant and treasury owners, signed customer agreement and agreed settlement process |
| IQ | Start with reviewer-assisted coding and shadow scoring | Authorized terminology, annotation custodian, specialty groups, preapproved thresholds, independent holdout and acceptance reviewer |
| Expansion | Risk and Quality after their evidence is approved | Payment year and populations, independent scores, authorized national comparison data, measure year, licensed specifications and applicable certification |

## Work by owner

1. The platform lead connects a protected runner and target cluster using managed access. Provision approved PostgreSQL, Keycloak, Temporal, Kafka, Dapr, Redis, APISIX, TigerBeetle and related runtime services. Use [deployment settings](../deploy/settings.example), [operations](OPERATIONS.md) and [release checks](RELEASE.md). Confirm backup restoration, recovery targets, support coverage, capacity tests and rollback. Keep a synthetic candidate workspace separate from production traffic.
2. The practice and integration leads authorize the EHR test endpoint. Supply FHIR_CHECK_EOB and FHIR_CHECK_DOCUMENT as matching synthetic IDs on the acceptance runner. The live check reads R4 capabilities, the EOB, the linked final or amended inline text document and its digest, then checks partner capabilities. A scan-only EHR needs an approved document path before this check can pass.
3. The clearinghouse and treasury leads follow [payer acceptance](PAYER-ACCEPTANCE.md) and [EDI rollout](PRODUCTION-EDI.md). Bring the account, payer and provider enrollments, licensed code files, companion guides, test acknowledgments and remittance-to-deposit evidence. Use the payer's approved test process. Stedi [enrollment lookup](https://www.stedi.com/docs/healthcare/api-reference/get-enrollment) reads a submitted request. No local command can grant enrollment.
4. The privacy and security leads determine applicable agreements, permitted uses, retention, incident procedures, staff access and approvals. Review [HHS business associate guidance](https://www.hhs.gov/hipaa/for-professionals/privacy/guidance/business-associates/index.html). The evidence checks compare files and signatures. They cannot assess the truth of a document or grant compliance status.
5. The clinical and actuarial leads review the datasets, proposed automation boundaries and independent expected values below. A human reviewer remains responsible for coding and submission decisions.

## Assemble a candidate without changing production

On the protected runner set the approved route, tenant, target, exact image digest, guides and all offered product bundles first. The existing deployment supports one billing identity and route per acceptance run. Configure the same bundles on the runtime and runner. Omitted tier variables retain full access and require all four product approvals. For a dedicated standard-pricing pilot, use the following only after confirming the contract.

```sh
export MEDOPS_PRODUCTS_PRACTICE=Revenue,Integrity
export MEDOPS_PRODUCTS_GROUP=Revenue,Integrity
export MEDOPS_PRODUCTS_ENTERPRISE=Revenue,Integrity
export EDI_GUIDES=270,276,837P
python launch.py init "$ACCEPTANCE"
python launch.py inventory "$ACCEPTANCE"
```

Use a new protected path outside Git. The generator adds 835 automatically and leaves all approvals pending. It captures the route as configured at initialization. Regenerate in a new folder if the route changes. Inventory lists missing files, changed digests and proposed hashes. Review them independently before filling approval fields. Inventory never marks anything accepted. Keep the generated files and outputs outside Git.

The root manifest and payer matrix use the [EDI runbook](PRODUCTION-EDI.md). Each iq/PRODUCT subfolder has its own scope.json and evidence PDFs. Follow the [IQ signing procedure](IQ.md). Use three distinct public keys for IQ, payer release and monitoring. The IQ key is supplied as MEDOPS_IQ_AUTHORITY on the runner and publicKey in the medops-iq-approval ConfigMap in Kubernetes. Signing remains outside the application.

For capacity evidence, run `PYTHONPATH=. python checks/production_capacity.py --url "$PUBLIC_URL" --users 5000 --duration 300 --output "$ACCEPTANCE/capacity.json"` only against the approved isolated target. Supply at least three authorized tenant bearer tokens as the JSON array MEDOPS_LOAD_TOKENS on the protected runner. The command never prints tokens or response bodies. It requires zero errors and p95 at most two seconds.

Provide recovery.json from the actual independent multi-region restoration drill with kind=production-recovery, target, image, end, rpo_seconds, rto_seconds, verified_restore, financial_reconciled, duplicate_postings, multi_region and independent_reviewer. The release checker requires RPO <= 300 seconds, RTO <= 1800 seconds, reconciliation, no duplicate postings, and an independent reviewer. Put each JSON report's SHA-256 in the corresponding acceptance record's report_sha256 field. `python launch.py inventory "$ACCEPTANCE"` proposes hashes but never approves evidence.

## Test the IQ inputs

Use restricted, independently adjudicated records. Never ship validation datasets inside images. Select clinical targets before inspecting the results. Each reference JSON needs owner, a different reviewer and a positive integer minimum sample size. These are internal release checks. NCQA, CMS and payer acceptance remain independent.

* **Integrity**. Follow the [annotation format](IQ.md). Train the baseline with iq_validation.py or run the optional CPU training command below in a separate Python 3.12 environment with the application dependencies and PyTorch (tested on 2.8.0+cpu). It trains a small contextual transformer on labeled candidates, blends 25% teacher probability with 75% human label and evaluates the resulting compact classifier against withheld patients. Only the compact model is eligible for shadow use. Use a separately locked test cohort for final qualification. Run iq_validation.py with that cohort, the library and the training report. In the reference provide the precomputed dataset and library digests using cms_v28.digest on the respective JSON inputs, groups listing each specialty, precision_bps and recall_bps. The minimum applies to documents in every group. Missing positives, undefined precision and missed targets fail. The model and terminology digests bind the approval.
* **Risk**. Use [CMS software](https://www.cms.gov/medicare/payment/medicare-advantage-rates-statistics/risk-adjustment/2026-model-software-icd-10-mappings) and the [V28 adapter](IQ.md) to generate the actual packet. Supply an independently prepared reference with cohort digest and results keyed by pseudonymous member. Each row has segment, all nine integer scores in ten-thousandths and a sorted hcc list. Require exact member coverage, hierarchy and scores. This adapter covers the 2026 V28 package only. Have the actuary confirm enrollment, vintage and scope.
* **Quality**. Compare cohort_build.py output with independently calculated results. The reference includes matching plan, period, versions, segment, measures (list) and results (member key to measure and disposition map). Include Met, Gap and Excluded fixtures for each measure. Obtain applicable [NCQA certification](https://www.ncqa.org/programs/data-and-information-technology/hit-and-data-certification/measure-certification/) and authorized benchmark inputs. A fixture comparison cannot certify a measure.

```sh
python iq_train.py development.json library.json > training.json
python iq_validation.py holdout.json library.json training.json > evaluated.json
python iq_qualification.py Integrity evaluated.json clinical-reference.json > "$ACCEPTANCE/iq/Integrity/qualification.json"
```

For Risk and Quality substitute the product and matching actual and reference files. Revenue uses its existing payer, clearinghouse and deposit evidence. Generate the unsigned product payload with iq_evidence.py for each enabled product. The approver independently reviews the protected source data and calculations, then signs the exact payload. Save the envelope as signed.json in that product's folder. Upload the same envelope to IQ in the isolated candidate workspace. Verify the initial customer, payment and settlement evidence through the approved onboarding process. The online check expects a real reconciled paid invoice and a populated tenant. Never create a live charge solely to satisfy this test.

## Final decision

```sh
python launch.py check "$ACCEPTANCE"
python launch.py check "$ACCEPTANCE" --online
deploy/release.sh validate-production
```

The offline check deliberately reports incomplete live checks. The online check first verifies local approvals. It then compares them with the candidate tenant's stored envelopes and checks configured services. Review every issue with its owner. The release command uses the same checks. A pass permits release review only. Require the designated human go-live decision and rollback plan. Keep autonomous dispatch off until the [supervision requirements](SUPERVISOR.md) are independently met.

## Three cloud-agnostic pilot environments

The Kubernetes and Helm profiles use no cloud-specific API, identity provider or storage class. Select any compatible managed or on-premises cluster. Prepare three namespaces or separate clusters with the same namespace names. Each needs its own database, Temporal namespace, Kafka credentials and topics, ledger, test Stripe configuration, DNS, TLS certificate, EHR test endpoint, OIDC client, test signing keys and synthetic data. Never point a pilot at production resources. Network separation and storage isolation require the operator to provision the underlying services. Namespaces alone do not establish those boundaries.

| Profile | Namespace | Use |
|---|---|---|
| stedi | medops-pilot-stedi | Professional billing for PT, rehabilitation, sports medicine and orthopedics through the Stedi path |
| partner | medops-pilot-partner | Second practice or alternate clearinghouse using the contracted gateway interface. Obtain the selected vendor specification and qualification evidence before real exchange. |
| plan | medops-pilot-plan | Full suite for health-plan Risk and Quality comparisons with independent fixtures. No payer dispatch. |

Install APISIX CRDs and ingress, Dapr, network policy support and the Temporal service. In each namespace provision the runtime and Kafka Secrets medops-global-runtime and medops-global-kafka, TLS Secret medops-global-tls and test ConfigMap medops-iq-approval. Set PUBLIC_URL inside the runtime Secret to the namespace subdomain on BASE_DOMAIN. Set CONTEXT, BASE_DOMAIN and IMAGE on the protected runner. Use the registry's immutable digest. Run the following from the repository root.

```sh
for pilot in stedi partner plan; do
  sh deploy/pilot.sh "$pilot" validate || exit 1
done
```

Validation renders Helm and asks the Kubernetes API for a server dry run. After environment approval use install in place of validate for each pilot. All profiles force test billing, disable EDI delivery, polling and payer dispatch, and reject a production overlay. Use approved test fixtures. These deployments do not submit payer certification tests. For an authorized partner test use its separately controlled test environment. Keep each approved production route in a separate production deployment using deploy/release.sh and the production profile. The current full RCM production check still requires payer and settlement evidence even when the health-plan pilot is analytics-only.
