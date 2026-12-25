# VAARADHI Share & Earn Android handover

## Build 26

Android package `com.varadhi` uses Play Integrity Standard with project `730020121705`. The compile-time option is `GROWTH_PLAY_PROJECT`. Never put a service account, JWT or Play server credential in this app. The app requests fresh evidence for every install attempt. A failed verification leaves ordinary reading available.

Use the existing production ad config and release signing setup. Build an APK for sideload checks and an Android App Bundle for a Play testing track.

```powershell
flutter build apk --release --build-name=1.8.7 --build-number=26 --dart-define-from-file=config/ads.production.json --dart-define=GROWTH_PLAY_PROJECT=730020121705
flutter build appbundle --release --build-name=1.8.7 --build-number=26 --dart-define-from-file=config/ads.production.json --dart-define=GROWTH_PLAY_PROJECT=730020121705
```

Choose a new version code if 26 has already been uploaded. The server controls availability. Confirm the target environment exposes the current referral status endpoint and campaign fields before rollout. Check signing certificates against both public hosts and the Play app signing certificate.

## Reporter checks

1. With a test reporter, compare Profile, My News and the wallet when the campaign is enabled and disabled. Ordinary sharing must remain available. Pending and rejected posts have no tracked sharing action.
2. Open the reporter’s own approved entry. The backend maps approved posts to the published reporter label. Use Share & Earn. Confirm the Android share sheet contains the title and the exact server URL with its ref parameter. Share Again requests a fresh link for the current campaign.
3. Confirm the dashboard shows the campaign’s actual milestones, not example percentages. Compare clicks, installs, opens, reviews and qualified readers separately. Check pagination, blank thumbnails, View News and Bonus History.
4. With test data, verify that only incremental credits reach the wallet. Compare recorded rupees and coins for each Reporter Growth Bonus entry. Check withdrawal holds and balances after refresh. Never exercise payout tests against real funds.

## Reader checks

1. Open an ordinary and a tracked HTTPS story on both cold and warm starts. Only the trusted public hosts `vaaradhinews.com` and `www.vaaradhinews.com` participate in tracked web routing. Public ref values do not establish install credit.
2. For attribution, use a Play-distributed test build with a fresh tester and a genuine shared story. Follow the browser’s Play button, install, start onboarding, interrupt it, reopen and create a new account. Verify the story and referral belong to that account. Avoid recording raw tokens, phone numbers or device identifiers in the test report.
3. Confirm the backend verifies the Standard Integrity package, license, timestamp, device and request hash. Test with a rejected verdict and with the verification service unavailable. Confirm there is no request without evidence.
4. Interrupt the network after registration. On recovery the app must check status before another write. Also test an existing reader, self-referral, a different login, a duplicate claim and an expired or removed story.
5. Wait for the actual shared story to load. Check that a different story, inactive app, lock screen, modal, full-screen ad and phone verification do not add reading time. The phone verification prompt is optional for ordinary reading. Verify binding against the reader’s own profile. Test a mismatching phone.
6. Change campaigns while an old claim remains open. The original claim’s minimum and expiration govern reading. Check both review and pending outcomes. Backend processing, review, budgets and holds determine actual credit.

## Limitations

A local APK installation only exercises ordinary routing and UI. Real Play referrer delivery, licensing, Integrity, SMS, server qualification and payout settlement require the corresponding external services. The stopwatch counts visible time within a running process. On process restart it starts from zero after status recovery, so time away never counts.
