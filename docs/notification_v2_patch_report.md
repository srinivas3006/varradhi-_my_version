# Flutter notification integration v2 · 22 December 2026

This update supersedes the implementation status in the earlier review for backend handover 482fad8. The workspace remains at **1.8.7 (26)**. No APK or Play upload was produced. Older binaries do not contain this patch. Production data and the legacy backfill were left untouched.

## Flutter changes

- Guest registration, signup, login, authentication refresh and authenticated device registration send integration version 2. Installed version and a positive integer build come from PackageInfo when available. A missing package value is omitted. A subsequent request retries the lookup.
- The guest profile uses installation headers. Token-only updates omit the saved hierarchy. A separate pending explicit choice can still be submitted for verification. Pending confirmation requires HTTP 201, matching selected canonical IDs, no stale lower-level selection and confirmed status.
- Fresh state and district start blank. Existing names remain usable without becoming evidence of consent. The reader may confirm an unverified location, change it or defer for three days. A unique directory match is required to turn a legacy name into an ID. Ambiguous names use the picker.
- Login and signup read account home. The app offers a choice when the account and device disagree, preserves intentional confirmed state-only coverage, and stores a decision for the account and location pair. Spotlight also offers confirmation after reading several stories. Guest home is restored on logout.
- Credential migration verifies secure readback before removing the old copy. Recovery checks token health, scope and reported build. The app retries Firebase setup after connectivity returns or on resume and records notification permission completion after the request. Existing receipt storage, separate public receipt client and navigation handling remain in use.

## Sanitized test evidence

All 300 tests in the targeted notification, location, authentication and poll run passed. Dart analysis of the 20 changed files found no issues. All examples below are **simulations**. No production notification was sent. The guest test begins with empty local storage and denied GPS, selects Ranga Reddy, rotates the synthetic Firebase token and then selects Vikarabad.

Guest-device POST extract from the test adapter

```json
{"device_type":"android","notification_integration_version":2,"location_source":"manual","location_confirmed":true,"state":"Telangana","district":"Ranga Reddy","state_id":"aed82347-d058-479e-8a65-3c5ef3e0b09a","district_id":"0c43f4ad-07ca-4d44-bc36-95869c8f4314","country":"India"}
```

Simulated HTTP 201 response

```json
{"data":{"location_confirmed":true,"canonical_state":"aed82347-d058-479e-8a65-3c5ef3e0b09a","canonical_district":"0c43f4ad-07ca-4d44-bc36-95869c8f4314","is_active":true}}
```

The clean-storage harness had no package provider. A separate test injected a synthetic version and build, verified integer build reporting and exercised a healthy session reporting an older build. The sanitized health fixture for that test was `{"data":{"app_build_number":1,"push_sync_required":false}}` with the session ID removed.

## Release checks still required

Use an approved test installation and a Play-compatible signed upgrade. Verify the actual installed build, unchanged credentials, language, theme, saved stories, notification opt-outs, reporter data and account switching. Check that a failed secure write leaves the old secret intact. Verify Ranga Reddy and Vikarabad server records, state-only selection, manual and accepted GPS changes, offline logout and token rotation. Compare controlled foreground, background and terminated deliveries with received and opened reports. Android may display a tray notification before Flutter observes delivery. A missing receipt alone cannot establish delivery failure.

A missing guest credential leaves a selection pending when registration is unavailable. A missing account profile defers reconciliation. A dismissed prompt uses the local three-day cooldown. A shared phone upgraded while already signed in may lack a separate historical guest snapshot. Such a local place is unverified until the reader confirms it. Keep the backfill on hold pending acceptance.
