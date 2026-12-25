# Vaaradhi 1.8.7 (26) release verification

**Latest build — ShareUpdate.** Use the signed APK and AAB in `build/production/1.8.7-26-ShareUpdate/`. Both contain the Android JPEG worker and updated Flutter sharing code. Both signatures match the previous certificate. Bundletool, archive integrity and alignment checks passed. Flutter app libraries match across both files for all three architectures. See the adjacent SHA256SUMS.txt.

Test immediate and repeated taps on Android 11, including an uncached story, a slow photo, and a return from WhatsApp. Check photo colors, Telugu text, the 150-character excerpt limit and the article URL.

**Previous build — ArcRecovery.** This introduced the Android 11 swipe recovery patch and predates the sharing changes. Repeat the [swipe checks](arc_flex_acceptance.md) with ShareUpdate on the affected phone before rollout.

**December 23 release candidate.** The dated APK and AAB in `build/production/1.8.7-26-20261223/` matched the previous release certificate. Bundletool, ZIP integrity, alignment, package and version checks passed. The updated Arc Flex shader and all three compiled app libraries match across the APK and AAB and differ from December 22. See `SHA256SUMS.txt` alongside these files.

On the affected phone and a previously working phone, drag slowly in both directions, cancel midway, complete rapid swipes and repeat after reopening. Confirm the headline and controls stay upright throughout. Also verify the action bar sits directly above a breaking strip and returns to normal after dismissal.

Keep the sibling `symbols/` directory private for crash investigation. Use the ShareUpdate AAB for Play internal testing. Hold public rollout pending the checks below.

## December 23 source stability checks

The source now includes the orientation and spacing fixes, a height cap that counts Android navigation space for tall ads, handling for an explicit invalid refresh token and an awaited manual location selection. Temporary server failures preserve the session. Ad ranking, frequency and delivery rules remain unchanged.

The following runs overlap. The December 22 binary results below remain historical.

| Offline run under build/reports | Outcome |
| --- | --- |
| stability-all.log | 226 test files, 2,419 passed, six tall-ad failures, one optional local HTTPS test skipped |
| stability-ad-recheck.log | 57 passed after the height fix, including all six failures and three additional test files updated for current ad hosts, signed-out headers and V2 tracking |
| stability-layout.log | 71 passed including screen resizing, larger text and startup recovery |
| stability-final.log | 56 passed with Arc Flex and multi-format capability enabled, including refresh handling, navigation spacing and location permission checks |
| stability-analysis.log | No application diagnostics. One unused test helper warning and nine test-only informational findings |

The optional 100-refresh HTTPS test requires a local server on port 18443. No listener, phone or emulator was available. These runs used fixtures. They do not verify production responses, physical device graphics or Play upgrades. The earlier plain invalid-refresh and layout failures passed in targeted reruns. A single clean post-fix full-suite run remains unverified.

## December 22 binaries verified locally

- Both artifacts were generated together with the release Gradle tasks. Both target API 36, minimum API 24, package `com.varadhi`. Production settings came from `config/ads.production.json` and `config/release.production.json`. Use **both** files on future Flutter builds to retain the approved Arc Flex flag.
- APK signature and signed bundle verification passed with matching certificate SHA-256 `6ac4fdd7b908b14adfbc50882e3de7bda42e4e234e6d5ba8ed6774d2fef75dc8`. Java reported a self-signed certificate and no timestamp. Play upload certificate acceptance and code 26 availability require Play Console verification.
- Bundletool validation, ZIP integrity, APK 16 KB alignment and 64-bit native ELF alignment passed. ARM, ARM64 and x86-64 libapp.so files match across APK and AAB. Arc Flex, notification metadata and receipt paths, production API host and Firebase project were checked. The user approved Arc Flex after phone testing of the earlier combined build.
- APK SHA-256 `E8D1E045724B3E982DBCC3936E508C99242142194F4CAC2AC94DB706939AEA71`
- AAB SHA-256 `253CACAABC60A98B055C1637DF67086E1062973144D5D8E9D88F9BB5F58364A8`

## Regression evidence and open issues

The runs overlap and use different configurations. Do not add their counts. Local logs are under `build/reports/final-26-*`. Keep raw logs private.

- Production settings run interrupted after 1,078 passes, one skip and 19 failures. The offline continuation without the production ad flags recorded 1,368 passes and 11 failures. Automatic review blocked a production-config restart over potential ad tracking writes. The continuation used test HTTP blocking and mock adapters.
- A test-only fixture correction set signed-in state as well as a token, supplied a real district name for the invalid-to-valid location transition and checked the current article slot. Recheck recorded 67 passes and one failure. A separate offline authentication, tracking V2, revenue, four-face commercial and placement run recorded 88 passes and one failure.
- Both rechecks failed the same unstructured HTTP 400 refresh case. A structured token_not_valid response cleared the session, while the plain message “Invalid refresh token” left it signed in. Confirm the deployed invalid refresh response and verify the expired-session flow before rollout.
- Several older ad checks expect the retired ID-only queue or disabled host capabilities. Production uses exposure-based tracking and enabled multi-format negotiation. Legacy layout, gesture, impression timing and fullscreen expiry tests still need reconciliation with the current app. Check actual campaign rendering, timing, swipe cancellation and tracking with approved test inventory.
- Static analysis reported zero errors, two warnings and nine informational findings. The app warning concerns the manual-location Future returned inside a try block in location_permission_coordinator.dart. The remaining findings are in tests. Verify manual selection after declining a GPS match.

## Release decision

Use a clean test device for the APK and a separate Play installation for an internal-track upgrade. Verify login, expired sessions, data retention, phone restart and swiping, sharing, ads, search, video and [notification acceptance](notification_v2_release_acceptance.md). No live notification delivery or upgrade was confirmed by this build process. Keep public rollout and production location backfill on hold.
