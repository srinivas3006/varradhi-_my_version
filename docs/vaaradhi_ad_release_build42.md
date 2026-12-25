# VAARADHI Android 1.8.6 (42) — ad release checks

## Changes since build 41

- Full-page portrait ads use a tightly sized video surface when the existing crop policy selects cover. The 1080 × 1920 test source fills a 393 × 852 viewport in Spotlight, Splash, Reels and Shorts. The earlier captures showed 77 blank rows at each end. Wide, square and extremely mismatched videos retain contain fitting. Embedded borders in the source file remain visible.
- Home Top banners, Home Top breaking strips and the Home bottom sticky banner reserve separate areas for Sponsored and Close. The upper right remains available to the close button. Keep essential artwork away from both upper corners.
- The production build supplies the verified format selector to the API at https://api.vaaradhinews.com. Multi-format hosts use supported_ad_types and single-format hosts use ad_type. One decision per opportunity retains the server's ranking, frequency, eligibility and tracking. Empty inventory, expired offers and caps can still leave a slot unfilled.

## Release configuration

Use `--dart-define-from-file=config/ads.production.json` in future production builds. Do not combine it with older scripts that explicitly disable the selector. Keep the separate isolated acceptance configuration unchanged. Deployment confirmation came from the backend team via the project owner. The offline request tests intercept HTTP and do not contact the live server.

## Evidence

- [Signed APK](../build/reports/ad-production-42/vaaradhi-ad-production-42-1.8.6-42.apk) · [Signature and manifest checks](../build/reports/ad-production-42/apk-verification.txt) · [Compiled section hashes](../build/reports/ad-production-42/compiled-sections.txt)
- [Final ad regression run](../build/reports/ad-production-42/full.log) passed 541 tests across 35 suites using the release settings. This includes 15 host request checks, format and zone rejection, portrait video bounds, disclosure spacing and tracking.
- [Seven before-and-after comparisons](../build/reports/ad-production-42/comparison.html)
- [All 53 placement previews](../build/reports/ad-production-42/placement-gallery.html)
- [Measured video coverage](../build/reports/ad-production-42/video-coverage.txt)
- [Format, zone and selector checks](../test/ad_placement_matrix_test.dart)

The previews use Flutter widgets and synthetic images. Blue indicates the simulated player surface. The test suite uses valid exposure metadata and eligible routes for its corner and Spotlight fixtures. Current checks expect Sponsored disclosure, automatic dismissal of failed posters without impressions, and no video in the floating 3D pool.

## Before public rollout

1. Install over build 41 on a physical Android phone. Check native playback, mute, Skip and swiping in all four full-page video locations using non-billable test inventory.
2. Check the Home breaking strip and sticky ad on small and large screens. Tap Close and confirm it dismisses the ad without opening its destination.
3. In a controlled backend test, rank an unsupported format above an eligible one. Check that the eligible creative wins, the same device and placement are retained, and refresh and relaunch respect server frequency. Confirm no impression on preload or duplicate event on resume.
