# MedOps Global operating proposal

Decision for NewWave leadership. No entity has been formed, funding committed or customer secured by this release.

## Ownership and control

Start as a manager-managed MedOps Global LLC, wholly owned by the NewWave entity that can demonstrate rights to fund and license the product. Use Maryland if it is the principal operating location and counsel agrees. Confirm name, registration, registered agent, tax elections, foreign qualifications and ownership before filing. Review a Delaware corporation before admitting outside investors or issuing options. Model taxes and transfer costs with a CPA first. An independently run subsidiary remains an affiliate. Do not represent it as independent of its parent in procurement.

| Decision | Responsibility | Boundary |
|---|---|---|
| Business plan and cash | NewWave as sole member | Approve annual budget, debt, guarantees, equity, material IP transactions, sale and appointments. No implied parent guarantee. |
| Daily operations | MedOps GM with its own P&L | Hire and price within the approved budget and standard terms. Escalate nonstandard liability, exclusivity or commitments outside budget. |
| Oversight | Three managers including NewWave finance, MedOps GM and an independent payer or clinical leader | Monthly review. Require disclosure and recusal for related-party decisions. Send unresolved conflicts to independent counsel. |
| Clinical and privacy controls | Medical director and security/privacy lead | Either may stop a release. Business leadership cannot waive evidence or approve its own clinical results. |
| Government conflicts | NewWave contracts lead and independent counsel | Review each target and data source before pursuit, with a written mitigation decision or decline. |

## Formation checklist

1. Parent authorizes formation and a capped operating runway. Counsel prepares formation and operating documents and a delegation matrix. Confirm the actual member's legal name and NewWave brand rights. Obtain tax registrations, bank and merchant accounts, standalone books, cyber and technology errors and omissions coverage. Bind customer agreements in the correct entity.
2. Inventory repositories, employee and contractor assignments, prior work, data sources and licenses. Have the rights holder assign or license the specific product assets. Record background IP, improvements, sublicensing, termination and continuity rights. Keep federal deliverables, confidential methods, customer records, government environments, iQuartic assets and Onyx assets out unless specifically cleared. Public product descriptions grant no assumption of source or data rights.
3. Price shared engineering, finance and IT through an intercompany services agreement with schedules, timesheets, data restrictions, security obligations, exit assistance and audit rights. Document whether support staff can access data. Give MedOps its own identity boundary, GitHub organization, cloud team, keys, support channels and incident owner. Prefer a separate billing account. Review subcontractor and BAA requirements before authorizing access.
4. Draft commercial MSA, order form, pilot statement of work, data terms, BAA where appropriate, exclusions, security schedule, SLA, acceptance criteria, data return/deletion and reference permissions. Record legal and clinical approvals outside the application. Keep evidence references only in CRM.
5. Have finance review cash, runway, pipeline, signed contracts, collected cash, delivery cost and concentration monthly. The Executive page shows a single workspace's latest recorded period and open proposals. Reconcile to the general ledger before reporting. A proposal or simulated result is never recognized revenue.

## First 90 days from zero customers

Lead with a paid, retrospective MedOps IQ Medicare Advantage chart-evidence review. Target regional plans with an identified quality director and a manual review backlog. Keep MedOps RCM as a separate provider offering for rehabilitation practices. Prohibit sharing a payer's review strategy with providers. Screen both sides for conflict and disallow overlapping work where separation is inadequate.

| Period | Owner | Deliverable and funding decision |
|---|---|---|
| Days 1–15 | GM and counsel | Complete ownership, conflict and insurance review. Choose a quality or risk lead, clinical reviewer and technical owner. Build a list of 25 conflict-cleared organizations. Authorize only formation and discovery spend. |
| Days 16–30 | Commercial lead | Aim for 10 discovery conversations and 3 synthetic demos. Verify review volume, procurement route, baseline labor minutes, sponsor, data readiness and budget. Send proposals only to approved recipients. |
| Days 31–60 | GM and clinical lead | Seek one signed paid pilot. Offer a planning quote of $25,000 for 90 days, one product line, one integration, agreed sample and capped reviewer hours. Reprice using delivery cost. Test demand before growing headcount. |
| Days 61–90 | Security lead and payer | Begin the pilot only after clearance. Compare blinded baseline with assisted review on a frozen cohort. Track adjudicated accuracy, unsupported findings, reviewer minutes, costs and exceptions. Hold expansion until independent review. |

The pilot clock starts at authorized kickoff. Do not promise results within the launch quarter. Agree thresholds, sample size and independent replication before accessing records. Calculate unit cost as reviewer labor plus hosting, support and licensing divided by completed reviews. Use measured savings and margin to price annual contracts. A $1M monthly goal would require 40 accounts at $25,000 recurring per month each. A $25,000 pilot is a one-time fee. Neither amount is validated demand.

## Commercial workflow

Set chart value companyTenant to the dedicated business tenant. Grant individual admin identities only to authorized operations staff. Keep this workspace free of clinical records. In production, other tenants cannot access the CRM actions. A CRM verification records a review and does not unlock real data or a submission route.

1. Use an approved organization list. For a provider directory export run `python prospects.py export.csv new-folder --taxonomies CODE1,CODE2 --states MD,VA,DC`. It selects active organization records only, removes contacts and does not infer buying intent. Payer discovery needs a separate reviewed list. The format is an array of up to 250 records, for example:

       [{"company":"Fictional Plan","track":"Health plan","state":"MD","locations":5,"need":true,"buyer":true,"source":"approved-001"}]

2. Use Outreach → Import organizations, or have a separate signing host publish a reviewed batch with `python prospect_feed.py batch.json /exports --tenant sales --owner rep --sequence 1 --key /run/secrets/feed.pem`. Use an owner-only Ed25519 key outside the repository. Mount the directory read-only on the Temporal worker via prospectClaim, using the same filesystem UID or authorized read ACL. Set prospectPublicKey to base64 raw public bytes. Initialize the business workspace first. Wait for import acknowledgement before replacing current.json. Increase sequence by one. The signed file expires in three days. Monitor scheduler errors and the last import summary. A held file requires correcting and re-signing the unconsumed sequence.
3. Review priority at 70 points. Geography and segment each contribute 20, five locations 10, declared need 30, identified buyer 20. Treat this as a heuristic. Check suppression and affiliation manually, including alternate names. No messages are sent. Use Generate synthetic demo for a seeded Lab comparison. Never present it as customer evidence.
4. Record quoted monthly value, expected close and proposal reference before Agreement. Attach a ticket and expiry for each onboarding step. A different account verifies the same reference. Pilot, Evaluation and Renewed require all six current checks. A hold after expiry needs a new review. Stopping a CRM record does not terminate external access. Follow the separate offboarding process.

See [launch controls](IQ-LAUNCH.md), [clinical program](IQ-RELEASE.md), [regional operations](../deploy/digitalocean/README.md), [IRS classification](https://www.irs.gov/businesses/small-businesses-self-employed/llc-filing-as-a-corporation-or-partnership) and [FAR 9.505](https://www.acquisition.gov/far/9.505).
