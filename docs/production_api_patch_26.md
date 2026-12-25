# VAARADHI Android 1.8.7 (26) API verification

This test APK uses the existing production API origin and package `com.varadhi`. The backend and ad ranking are unchanged. Use the APK with `api-patch-26` in its filename. The earlier build 26 files predate this patch.

## Note for backend engineering

All 29 event names in the handover match the Flutter allowlist and the local Django analytics model. The supplied log identifies five rejected positions in a batch. It contains no event names and does not establish whether they were distinct. No unsupported name was found in current bulk producers. The earlier APK discarded rejected batches, so their original values cannot be reconstructed from its queue.

Please check whether existing server diagnostics retain the rejected `event_type` strings and app build for those requests. Share only the event names and build, without tokens, metadata or user identifiers. The new client keeps up to 500 rejected rows locally in `analytics_quarantine_v1`. The reason `unsupported_event_type` identifies an unsupported name recovered from an old queue. A row flagged by server index may instead have a different invalid field. Unindexed rejections are held for review without replaying the batch.

## Offline verification

Flutter analysis found no issues in the 12 checked files. The focused run passed 247 tests, including analytics, authentication, notifications, device identity, Share & Earn and active v2 ad tracking. A separate reliability suite passed 53 tests in a combined run with two failures. Both expect the disabled legacy ad queue to accept ad-ID-only events. Runtime ad tracking requires a backend exposure and uses a separate endpoint.

- A simulated 50-row submission with five rejected indexes retried the other 45 with their original UUIDs. Tests also covered a successful 50-row request, offline migration, duplicate IDs, queue restart and rate limiting.
- Concurrent 401 responses shared one refresh. A replacement refresh token persisted in mock secure storage. An invalid refresh cleared the login. Connectivity and server failures preserved it.
- Guest calls skipped protected endpoints. Guest registration, authenticated handoff, token rotation and a token conflict used the same installation ID.
- Duplicate notification opens resolved the parent ID against inbox rows. The read request used the row ID with an empty JSON body. A simulated 404 was handled silently.

## Android acceptance

Use an authorized test account and test push. Verify foreground, background and terminated-app taps open the intended news, including an unavailable inbox row. Verify guest use, sign-in, restart, expired access, offline recovery, FCM rotation and logout on the same installation. Confirm 202 responses and stable event IDs in server diagnostics. Verify that a guest sends no authenticated inbox or device-token requests.

Real Firebase delivery, Android secure storage and production responses require device verification. If the original installation credential or required migration token is unavailable, the app keeps the existing device ID. Backend-assisted recovery may be necessary.
