# Vaaradhi 1.8.6 (28) recovery evidence

Package com.varadhi. Production origin https://api.vaaradhinews.com.
APK SHA-256 983B278522B86BAC2084D26D186609C3E9B5875D9ED4E8600F2051E1EABC640C

The Flutter fixture run began 2026-12-23T20:48:41.886+05:30 and ended 2026-12-23T20:50:23.124+05:30.
74 passed, 1 skipped (general managed delivery disabled). Only the Spotlight four-face flag was enabled.
These times describe the local test process. No live requests or ledger entries are represented here.

## Reproduce locally

From the Flutter project root run

    flutter --no-version-check test --no-pub --concurrency=2 --dart-define=ADS_SPOTLIGHT_FOUR_FACES=true -r expanded test/spotlight_integration_patch_test.dart test/ad_tracking_v2_test.dart test/four_face_ads_test.dart test/ad_frequency_policy_test.dart test/ugc_upload_test.dart

The controller test visits 100 parent stories, calls each opportunity three times concurrently and once after completion, refreshes twice concurrently at index 50 and revisits the first 50. It asserts one POST per requested index and the same installation header throughout. The mock returns the following sanitized fragments.

| Content index | Decision result |
| --- | --- |
| 6, 49, 50 | HTTP 200 {"data":{"should_show":false},"errors":null} |
| 96 | HTTP 502 with Retry-After 1 second |
| 97 | No POST during cooldown |
| 98 | After 1.1 seconds, HTTP 200 with should_show false |
| 99 | HTTP 200 with should_show true and one four_faces three_d offer inserted at page 100 |

These indices are simulation inputs only. Separate renderer tests recorded one impression and one viewability event for one fixture exposure across rotations and pause/resume, with HTTP 200 {"data":{"recorded":true},"errors":null}. A simulated HTTP 409 {"errors":{"details":{"creative_revision":"changed"}}} invalidated only the old offer. Offline, 502, 503 and 504 tests recovered on a later opportunity. UGC tests rejected concurrent submission and restored an uncertain draft in a new controller. The accepted case resumed upload and the unresolved case kept the draft. Both had one submission call total.

## Phone and ledger checks pending

ADB showed no device. No real exposure IDs or production event timestamps were collected. Secure storage is unavailable in the widget test runner. Phone persistence, actual process restart, production worker retirement and ledger totals remain unverified.

1. Install the signed build over the existing installation without clearing data. Browse Spotlight as guest and signed in. Refresh, revisit stories, background during the first second of visibility, resume, scroll rapidly, then close and reopen the app.
2. Go offline briefly and reconnect. Continue to later eligible stories. Let the phone request fresh offers. For an empty destination check that tapping does nothing.
3. On a test account with approved test content, interrupt a submission and reopen. Verify draft reconciliation before retry and check for one server record.
4. For each real decision and event record ISO timestamp with offset, feed type, actual content_index, HTTP status, should_show, exposure_id, event_type and recorded or sanitized error field. Match by exposure ID against the backend ledger. Exclude headers, installation identifiers, tokens, user details and signed URLs. Keep deliberate expiry and revision mutations in fixtures or approved test inventory.
