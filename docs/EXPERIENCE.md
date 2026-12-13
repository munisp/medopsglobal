# Staff dashboards and external portals

[Insights example](Insights.png) · [Patient example](Patient.png) · [Web and mobile setup](WORKSPACE.md)

The examples use synthetic data. The local sandbox gives a single user access to demonstration roles. Keep the sandbox local. Configure production identity, subscriptions and tenant isolation before connecting a practice.

## Live workspace

Enable the existing Kafka producer, outbox and consumer deployments with the same KAFKA addresses and topic. Use a dedicated KAFKA_GROUP per deployment. The consumer checks each message against the authoritative workspace event and records the verified revision. Replay does not duplicate it.

Route /workspace-stream to the Go gateway. Allow streaming without response buffering. The gateway checks the authenticated tenant revision every four seconds and reconnects before the write timeout. No member fields are streamed. The UI prioritizes Kafka confirmation when configured. A lag of 12 seconds permits database fallback. If streaming fails the browser polls every 15 seconds. Scale-test this read traffic against the expected number of active staff before launch.

Overview, Claims, Alerts and Sharing refresh when idle. Editing, hidden tabs and specialized workflows defer replacement. Refresh manually when an update would overwrite work. A stale write fails the existing revision check. Select **Customize** to set the start view, grouping and card order. Card positions apply across perspectives. Preferences belong to the signed-in tenant and subject.

## Insights

Choose a group, metric, status and optional text filter. Save up to 20 report definitions per account. Definitions store the filter and title, so keep identifying information out of them. Reopening a definition queries the current workspace snapshot. CSV files are user downloads. Follow the organization's export controls.

Ask “How many open claims by payer?” then “By owner instead?” The local parser uses a controlled vocabulary. Optional model routing requires MEDOPS_ANALYTICS_MODEL=enabled, an approved HTTPS MODEL_URL, MODEL_NAME, MODEL_PROTOCOL and any credentials provisioned in the runtime. The adapter passes only recognized vocabulary and previous grouping choices. The model can select a supported report. It has no database or action interface. A failed call falls back to local rules. Check the displayed query and underlying groups before using answers.

Net recovery is posted cash less reversals in their reversal month. This excludes unposted estimates. A three-month moving average estimates the full current month using completed months only. The display covers up to 12 completed months and shows historical one-step mean absolute error. The estimate requires six months of history and activity in four of the last six. Verify source completeness since missing months after the first posting count as zero. This simple baseline needs validation against customer data before use for financial commitments.

**Map** uses an approved population cohort. Select a provider, state and source reference. The US tile view groups members by provider state, including an unknown bucket for unmapped providers. Measure counts come from the current reviewed Quality summary. Live displays suppress counts under 11 and rates where either met or unmet is under 11. This display rule alone does not certify de-identification. Provider state is unsuitable for inferring residence or travel distance.

## Claims, escalation and notifications

Select a claim and open **Claim journey** for the latest 200 events whose recorded reference matches the claim. Source imports and events that refer only to a separate object may be absent. This is an administrative timeline. It does not consolidate longitudinal clinical histories across EHRs.

An operator can escalate an open claim. Under **Alerts**, an administrator acknowledges the case, takes ownership and records a resolution reference. Filing deadlines and outstanding portal requests also appear here. Completing a patient request records the practice's completion reference. No outbound phone call occurs automatically.

The PWA supports opt-in Web Push for administrators over HTTPS. Configure MEDOPS_VAPID_PUBLIC on the API and MEDOPS_VAPID_PRIVATE plus MEDOPS_VAPID_CONTACT on the scheduled dispatch worker. Use matching VAPID keys, an approved mailto contact and protected storage for keys and subscription endpoints. The API accepts Google, Mozilla and Apple Web Push hosts listed in notifications.py. Confirm the target browser's push service before enabling. Renew opt-in every seven days and disable before returning a shared device.

A new deadline flag, escalation or portal request queues a generic notification. The worker checks queued work during sweep, retries with backoff up to five attempts and retires missing subscriptions. Monitor push_work entries with attempts equal to five. Provision retention and operational cleanup. No clinical detail or identifier appears in a notification. Subscription expiry can outlast a staff role change. Access to the actual case always requires sign-in. See [native APNs and FCM setup](AI-RELEASE.md) for the separate mobile opt-in.

## Separate portals

Use the following links on the deployed origin.

| Client role | Path | Scope |
|---|---|---|
| patient | /portal.html?role=patient | Claim status, callback request and request history |
| provider | /portal.html?role=provider | Reason, filing deadline and documentation review request |
| payer | /portal.html?role=payer | Reason, deadline, disputed amount and clarification request |

1. Provision a dedicated external account with the correct tenant, subject and MedOps client role. Keep external and staff roles separate. Use verified, non-identifying claim references.
2. An administrator verifies identity, relationship and disclosure authority outside the application. Under **Sharing**, choose one claim, one role, the verified subject, an authorization reference and an exclusive expiry date within 90 days. Demo subjects are demo-patient, demo-provider and demo-payer.
3. Open the portal in a separate browser profile. Test access with the intended user and an unrelated account. The application checks grants on every read and request. Only one open request per grant is allowed. The portal clears records when hidden and refreshes every minute while visible.
4. Resolve requests under **Alerts**. Revoke grants under **Sharing**. Revocation blocks subsequent access immediately. Content already visible can remain until the next refresh. No grant authorizes access to a complete staff chart, payment posting or payer adjudication.

## Native work

The iOS and Android companion uses /mobile/tasks for operator and administrator actions. A subscribed staff account may update an assignment and deadline, prepare internal appeal evidence or escalate. Each write includes a revision and idempotency key. If connectivity is interrupted, refresh before deciding whether another change is needed. Financial, external filing and approval controls remain in the web application. Confirm enterprise sign-in, screen privacy, device lock, large queues, task reassignment and interrupted writes on managed devices before distribution.

## Release checks

Run the Python suite, rebuild the gateway and run browser_check.py. To exercise the broker separately, start a disposable local Kafka broker at 127.0.0.1 port 19092 and run the following in a clean environment with the optional Kafka dependency. The drill creates a topic if needed and publishes a synthetic event.

```sh
KAFKA=127.0.0.1:19092 PYTHONPATH=. python checks/kafka_dashboard.py
```

Test the deployed gateway, independent identity accounts, Web Push delivery and model against approved staging services. The automated tests use controlled responses for the external model and push provider.
