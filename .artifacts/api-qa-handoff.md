# Vaaradhi Android API verification

## Backend handoff

The supplied production response identifies five invalid rows at indexes 0 through 4. It has no event values. Five rows may have the same value. The app and its available Git history contain one unsupported analytics call, category_select. The prior queue filtered that call before submission. The call has been removed. There is no evidence linking it to those five production rows.

The queue now accepts exactly the 29 supplied names. On the next occurrence, correlate the backend request ID and APK build with the rejected event_type values only. Avoid recording JWTs, FCM tokens, secrets, metadata or full payloads. The client retains up to 100 rejected rows locally under analytics_quarantine_v1 for diagnosis. A rejection without usable indexes is held for review. It does not automatically replay.

## Device verification before rollout

- Use a controlled test account and test device. The APK uses the configured AWS production service.
- Upgrade over the previous signed app with an existing offline queue. Confirm accepted events disappear, rejected rows stay isolated and retries reuse event IDs. Check that switching tabs or resuming during Retry-After causes no early request.
- Start as a guest. Verify no Authorization header on ads and no calls to auth/me, inbox or device-token. Confirm one guest registration, then log in and verify the authenticated handoff uses the same device, its session ID and secure credential.
- Rotate FCM. Confirm only one successful update per token and session. Log out, restart and confirm the original installation remains.
- Open a notification while foregrounded, backgrounded and terminated. Confirm the intended story opens once in each case. Match notification_id to the inbox row and verify only the row id is posted with an empty JSON object. Repeat with an unmatched notification and a 404 response.
- Expire access with several requests in flight. Verify a single refresh, one replay per eligible request, and no sign-out on network loss. Expire refresh and confirm the sign-in prompt.
- Compare analytics bulk request volume, 400 and 429 counts, and JWT refresh volume by APK build before wider rollout.

## Verified locally

The signed universal APK is vaaradhi-1.8.6-26-api-qa.apk, package com.varadhi, version 1.8.6, build 26. Android apksigner verified APK Signature Scheme v2. SHA-256 is 8264986136A76777A5EF4CCB5EB7B50F0763DCFF3CD3AB5B5EEA894B1C5788A8.

Dart analysis found no issues. The default suite passed 1,698 tests with one conditional skip. The skipped ad remount and resume test passed separately with ADS_MANAGED_V2 enabled. The APK uses the default feature flags. Production traffic, real Firebase delivery and physical-device upgrade behavior remain unverified.
