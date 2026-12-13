# MedOps workspace

[Desktop dashboard](Overview.png) · [Mobile web dashboard](Phone.png)

The overview starts with revenue. The selector changes the questions and shortcuts shown to existing users. It does not grant permissions. All amounts use USD. A refresh retrieves the current snapshot. A successful save reloads balances, flags and charts. The staff gateway streams revision notices for automatic refresh on eligible views. See the [operations guide](EXPERIENCE.md).

| Perspective | What to look for | Next action |
|---|---|---|
| Revenue | Dollars outstanding by payer and denial reason | Select a bar or legend entry to see the underlying open claims |
| Finance | Earned fees, recorded billing and remaining balances | Compare the fee register with the agreement and reviewed allocations |
| Clinical | Specialty volume and manual reviews | Check evidence and review the chart or specialty rules |
| Quality | Risk and quality review progress for authorized plan users | Open the product worklist to check tasks, gaps, evidence and releases |
| Operations | Analyst workload, follow-ups and status mix | Review routing, reliability and connections |

Select **Claims** to import files and work directly in the queue. Search by reference, payer or owner. Use the sort menu to put the earliest deadline or largest open amount first. The filter chip resets queue filters. Dashboard totals always cover the workspace, even when the queue is filtered. Due within three days includes past-due items. The ring displays the share of open dollars, while the operations and clinical bars count open claims. No synthetic historical trends are extrapolated from the snapshot.

Press Ctrl+K or Command+K for quick search. On phones use the bottom bar for Overview, Claims, Search and More. Escape closes the drawer. Role permissions are enforced by the API. The dashboards are for workforce accounts. External users access only the [claim portals](EXPERIENCE.md) through an explicit grant.

## Install the web app

Serve the existing gateway on HTTPS from the root origin. Allow the manifest, both PNG icons, mark.svg and sw.js on the same origin. Use Install app when offered, or the browser's home-screen installation action. Launch from the installed icon and sign in through the existing workspace. Test the target browser and organizational device policy before rollout.

The service worker returns an offline message on root navigation if the network is down. It does not write API results, documents or credentials to Cache Storage. No offline submissions are queued. A previously open screen can still show its last snapshot. Reconnect and refresh before working. User-initiated exports remain subject to organizational device controls.

## iOS and Android companion

The React Native project in mobile uses Expo. It shows organization totals, open balances by reason and counts by status. Risk and Quality totals require the corresponding plan access and admin role. GET /mobile/overview authenticates with the same audience, tenant and roles as the web API. It returns no claim IDs, patient fields, payer breakdowns, staff names or documents. Operators can also open Work to fetch a separate task list and confirm assignment changes, internal preparation or escalation. The native app holds its bearer token in memory and locks on backgrounding. Lock clears local state. The system browser's identity-provider session may still be active.

1. From mobile run npm ci. Run npm run bundle to export both Hermes bundles. Use npm run ios on a configured macOS development host or npm run android with the Android SDK. The unconfigured build offers a synthetic preview. A production build needs all three environment variables below.
2. Register a public OIDC client with authorization code and PKCE S256. Use the standalone callback medopsglobal://callback. Confirm ownership of the proposed com.medopsglobal.companion identifiers before signing. Include the MedOps API audience and its client roles, tenant and subject claims. Keep client secrets out of the app.
3. Set EXPO_PUBLIC_MEDOPS_ORIGIN to the HTTPS origin without a trailing slash, EXPO_PUBLIC_MEDOPS_ISSUER to the realm URL, and EXPO_PUBLIC_MEDOPS_CLIENT_ID to the public client identifier. Rebuild. Check that the API is reachable from managed devices. Use an installed native development build for redirect testing.
4. Verify sign-in, dismissal, expiry, subscription denial, app switching, lock and refresh for each role. The full workspace link opens the system browser with its own sign-in. Test VoiceOver, TalkBack, enlarged type and app-switcher privacy on actual devices. Verify device management, distribution certificates and release approval before publishing.

## Verification

Run python -m unittest test_mobile for the aggregate API and install assets. Build the gateway and run python browser_check.py with Playwright Chromium. The browser test covers chart filtering, stakeholder perspectives, quick search, claims and clinical workflows, and network loss on desktop and mobile. The previews use synthetic records. A successful JavaScript export does not establish device compatibility, store approval or production identity-provider acceptance.
