# Launch runbook for the 2027 assessment and specialty pilots

The public campaign is managed separately in the MedOps Global website. Requests open an email draft. A human monitors the approved NewWave inbox and acknowledges requests within one business day. Never invite records by email. There is no automatic CRM ingestion. Triage unexpected sensitive content under the incident procedure.

## Recruitment

1. Check conflicts with NewWave work, suppression records, ownership and permission to contact. In Outreach → Import organizations, use design-partners.json after review. Zero locations means unknown in this list. These are Maryland research candidates only. Retain one Design27. source per approved organization. Check the latest import for duplicates. No messages are sent.
2. Ask the payer risk VP and compliance lead for 20 minutes with the fictional study. Ask practice operations and billing directors for one payer and one workflow. Confirm their EHR, technical owner, decision authority, independent ownership and willingness separately. Do not assume any prospect uses a specific vendor.
3. Record discovery, scope, agreement and the proposal ticket. Follow all onboarding checks with a separate reviewer. Outreach tracks distinct organization names in Pilot, Evaluation or Renewed with current checks. Manually confirm two independent payers and three distinct practices. A CRM count cannot prove independence or signature authenticity.
4. Have the plan appoint independent reviewers and an adjudicator with disclosed conflicts. Predefine the sampling frame, exclusion reasons, denominators, linkage checks, blinded comparison, missing evidence handling and stop rules before access. Compare new and corrected errors, time per case and unresolved cases. Report uncertainty and avoid extrapolating a single category to the whole book. Keep filing, coding decisions and incident escalation with the sponsor. Require written acceptance before expansion.

## Connection commissioning

Use an isolated deployment per customer and environment. Configure FHIR_TENANT and the chart ehrRouteSecret from an approved vault. Restrict egress to approved service hosts. No secrets, export URLs, identifiers or payloads in tickets or logs. Use separate test and production applications. No live routes are included.

|Route prefix|First request|Check|
|---|---|---|
|FHIR_EPIC_|[Backend app](https://open.epic.com/DeveloperResources), public key registration and site enablement|Epic, R4 Patient and linked Encounter|
|FHIR_ORACLE_|[Millennium system app](https://docs.oracle.com/en/industries/health/millennium-platform-apis/authorization-framework/), customer domain and grants|Oracle, supported linked read|
|FHIR_ATHENAHEALTH_|[App authorization](https://docs.athenahealth.com/api/guides/authorization-overview), approved practice and system scopes|athenahealth, supported linked read|
|FHIR_MODMED_|[Certified bulk access](https://portal.api.modmed.com/reference/authentication-2), approved Group, signing key and approved export location|ModMed, restricted Group export only|
|FHIR_WEBPT_|[Interface agreement](https://www.webpt.com/integrations), test message and secure feed|WebPT, narrow MDM/ORU single PDF evidence hash|
|FHIR_RAINTREE_|[Partner onboarding](https://www.raintreeinc.com/partner-with-us/), approved export layout and totals|Raintree, mapped file reconciliation|
|FHIR_PROMPT_|[Support](https://www.prompthealth.com/support), customer-authorized export contract|Prompt, mapped file reconciliation|

Run python priority_ehr.py for configuration inventory. Run python priority_ehr.py check with a JSON object on protected stdin, never in command history. FHIR example {"vendor":"Epic","patient":"fixture","refs":{"Patient":"fixture","Encounter":"visit"}}. Review returned linkage evidence for only the approved resources. Metadata alone proves no clinical coverage.

For new OAuth routes set prefix plus URL (FHIR base), TOKEN_URL, CLIENT_ID, SCOPES, AUTH (basic or private_key_jwt), ENV (test or production). Basic uses CLIENT_SECRET. JWT uses KEY_ID, ALG (RS384 or RS256 according to registration) and PRIVATE_KEY (PEM). ModMed adds GROUP. Pin exact granted scopes. Set EHR_APPROVER_KEY to the base64 raw Ed25519 public key independently managed by security. This disables legacy static tokens across that deployment. Keep the approval signing key offline and separate from route administrators.

The approver signs exact UTF-8 JSON bytes with tenant, prefix (including trailing underscore), config (all the uppercase suffixes above except secrets and RELEASE, string values), start and expires (Unix seconds up to 90 days apart), vendor and customer (approval ticket references), and uat (required production acceptance reference). Store RELEASE as JSON with payload and signature both standard base64. References are checked for presence and syntax. The approver must inspect underlying evidence. Test signing examples are in test_priority.py.

ModMed input {"vendor":"ModMed","group":"approved-group","output":"/secure/new.ndjson"}. Verify Group route and supported types with the site first. Only same-origin outputs up to 64 MB total, no partial errors or pagination. Use encrypted staging with restricted permissions. Reconcile patient membership and all resources before downstream import. Investigate timeouts before restarting jobs.

Specialty feeds require a separately provisioned authenticated transport and approved mappings. Pass WebPT vendor, tenant, patient and message (CR-separated HL7) with SENDER and FACILITY configured. Reconcile the returned message and document digests in the receiving system. This validates envelope structure only. For Prompt or Raintree use the review_examples Migration packet, with vendor and source both equal to the route name, tenant set and MAPPING configured as the approved JSON column map. Check totals and duplicates against vendor controls. No native API, remote transfer, chart ingestion or writeback is implied by these offline checks.

Reject any tenant mismatch, failed linkage, unexpected permission, missing totals or unapproved data. Test revoke, replay, outages, restore and audit retention in staging. Require privacy, security, clinical and integration owners to approve each site and workflow, applicable agreements and permitted data uses. Start with synthetic fixtures. For rollback disable the route, revoke vendor credentials, isolate staged files and reconcile outstanding work before retry.
