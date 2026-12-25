# Vaaradhi notification V2 acceptance

Target Android package `com.varadhi`, version **1.8.7 (26)**. Backend reference `482fad8`. All device checks and actual responses below are pending. The [patch report](notification_v2_patch_report.md) contains simulated examples only.

## Use two separate test installations

1. **Upgrade phone** — Start with the existing Play installation. Record its version and the non-sensitive baseline below. Keep app data intact. If Android rejects the APK signature, stop and use an authorized Play internal testing update after checking version code availability and the upload certificate. Never uninstall or clear data on this phone to force an upgrade.
2. **Fresh phone** — Use a separate clean test device or Android profile. Install the RC APK. Deny GPS, allow notifications, select Telangana and Ranga Reddy manually, then reopen the app. Confirm that the chosen district persists and matches the guest record.

## Device checklist

- [ ] Compare sign-in state, saved stories, language, theme, notification preferences and opt-outs, reporter rewards and account information before and after upgrade.
- [ ] Confirm continuity of the installation via successful authenticated installation requests and backend confirmation. Record only a yes/no result. Check Firebase registration on startup, login and token refresh.
- [ ] Check legacy Hyderabad confirmation with an existing unconfirmed test record. Check state-only selection without an old district. Check GPS denial and failure without inferring Hyderabad.
- [ ] Change Ranga Reddy to Vikarabad. Check guest, login, authenticated change, account switch and logout separately. Confirm no location leaks across accounts.
- [ ] On a controlled mismatched account, compare health flags before and after reconciliation. Repeat a location change offline, reconnect and verify eventual sync after relaunch.

## Actual response worksheet

Use authorized test records and backend logs. Record the test case, UTC time, HTTP status and only the relevant returned fields below. Mark missing fields as absent. Keep request values separate from response values. Never include raw headers, URLs with query strings, tokens, secrets, device or account identifiers, receipt credentials or complete payloads.

| Method and path under `/api/v1/` | Check | Actual status and sanitized fields |
| --- | --- | --- |
| POST notifications/guest-device/ | Registration, build and selected location | Pending |
| GET auth/locations/guest/ | Guest location readback | Pending |
| PATCH auth/locations/guest/ | Manual district change and state-only selection | Pending |
| GET notifications/device-token/ | Authenticated health before and after sync | Pending |
| POST notifications/device-token/ | Login and refreshed token registration | Pending |
| GET auth/locations/profile/ | Signed-in location readback | Pending |
| PATCH auth/locations/profile/ | Signed-in change | Pending |
| POST notifications/receipts/ | Received and opened events separately | Pending |

Expected metadata where provided is `app_version="1.8.7"`, `app_build_number=26`, `notification_integration_version=2`. For confirmed manual selection check `location_status="confirmed"`, `location_source="manual"`, `location_confirmed=true`, `location_confirmation_required=false` and the canonical state and district. Record actual `location_mismatch` and `push_sync_required` values on authenticated health checks.

## Controlled delivery

After installation and location readback, coordinate with the backend team using only approved test recipients. Verify global delivery, Ranga Reddy delivery with Vikarabad excluded, then Vikarabad delivery with Ranga Reddy excluded. Check foreground, background and terminated states. Record Firebase acceptance, visible delivery, received acknowledgement, opened acknowledgement, correct article and absence of duplicates separately. Android may display a notification before Flutter can observe it.

Keep public rollout and production location backfill on hold until acceptance.
