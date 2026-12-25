# Vaaradhi Arc Flex Flip

## Release scope

Run `tool\build_arc_flex_test.cmd` from a Flutter-enabled Windows terminal for the combined Notification V2 and Arc Flex test APK. It checks the animation flag before compiling and saves a separate file ending in `Arc-Flex-TEST.apk`. The Notification V2 RC and the test APK share a version number. Identify them by filename and verify a swipe after a cold restart.

This is a Spotlight acceptance build of com.varadhi 1.8.7 (26). The opt-in compile flag is `--dart-define=VAARADHI_ARC_FLEX=true`. Ordinary builds omit it and use the original cover and selection behavior. Keep the experimental APK out of Play distribution. The test APK uses the existing signing configuration and production service configuration. Use approved test accounts and inventory for device checks. The app does not bypass server eligibility or suppress billing.

## Existing flow and changes

Spotlight already uses a vertical PageView, persistent PageController, separate current-page notifier, neighboring page preparation and repaint boundaries. Its cover effect translated and shaded the outgoing story. Its halfway page callback also changed playback and ad selection. Poll initialization recorded an exposure even for a prefetched card.

With Arc enabled, the fractional page only drives the rendering. The pager accepts a depth-zero vertical scroll end at an integral page index. The Spotlight owner ignores the already committed index. Nested scrolling and a reversal back to the current page therefore do not select a new story. Existing media coordination, story analytics, rating prompts, ad selection, pagination and prefetch run on the committed selection. Prefetched polls wait for activation. The creative detector cannot infer visible area from a shader's rectangular bounds, so a moving page pauses qualification. Continuous viewability dwell must qualify again after settling. Previously recorded exposures keep their existing identifiers and deduplication.

The effect wraps the existing content tree, including articles, UGC, posters, full-screen creatives, anchored rails, videos, four-face surfaces, sponsored content, quotes and polls. It does not replace their renderers. The Shorts viewer remains separate. No API, ranking, ad frequency, or backend changes are required.

## Rendering and fallback

The two live pages overlap only during the fold. A runtime image filter samples each page in its own coordinate system. The lower part folds toward a curved hinge through 48% of upward progress. The upper part of the arriving page opens through the remaining 52%. Downward drags traverse the same geometry in reverse. Curvature peaks at 3.5% of page height. Cosine and sine projected lengths, aspect-dependent perspective, edge shading and a small antialiasing overlap keep the hinge continuous. No CPU screenshots or per-frame page image cache are used by the app.

Flutter keeps ownership of gesture arbitration, overscroll and target selection. A critically damped release settles in 350–450 ms according to velocity. Reduced motion uses standard vertical paging without shading or deformation.

When Arc Flex is enabled, low-RAM phones and devices without a verified shader use a curved clip, anchored compression and a moving shadow on the live pages. A memory warning or at least 10 slow frames over 16.67 ms in a 30-frame block also selects this lighter fold. A previously verified shader becomes eligible again after 15 seconds, with longer delays on repeated slowdowns up to 120 seconds. Changes apply between gestures. Returning from the background resets the frame budget.

On the affected Android 11 phone, open Spotlight with reduced motion off, swipe through at least 30 stories, reverse several times, pause for 15 seconds and continue. Check for a curved edge throughout, upright text, no gaps, no replayed ad and no sudden change during a held drag. Repeat after backgrounding and reopening the app. Repeat with reduced motion on and expect standard paging.

## Validation on 21 December 2026

The first render test caught a one-pixel endpoint blend. Centering the antialiasing band fixed it. All 12 core checks passed. Two integration tests then caught a late committed selection with the non-shader fallback. Using the same adaptive release for both visuals fixed the timing. All nine focused integration tests passed after that change.

The expanded run passed 103 tests, including synthetic ad decisions and exposure, four-face rendering, failed and successful video playback, strip swipes, poll cards, quotes, pagination, pinned stories, state and performance architecture. After moving angle calculations out of the fragment shader, 40 overlapping focused checks passed again. Analysis of the eight affected Dart files found no issues. These totals overlap and must not be summed.

The raster test draws the actual fragment program against two synthetic textures. It checks all alpha values across 12 positions at 100 × 200, checks the midpoint bow and compares repeated positions byte for byte. The headless widget tests use the non-Impeller fallback. They do not exercise the native Impeller image-filter pipeline on an Android or iOS GPU.

For a reproducible software measurement, run `flutter test --no-pub --dart-define=VAARADHI_ARC_FLEX=true --dart-define=ARC_BENCHMARK=true test/arc_flex_test.dart`. The Windows Flutter tester drew both shader layers into 360 × 800 offscreen pictures, rendered each image and read back its pixels. After five warmups, 30 samples measured 523.8 ms median and 653.3 ms p95 in the final run. This includes slow software rendering and CPU readback. The live app does neither screenshot capture nor pixel readback. These figures cannot establish device FPS or an on-device improvement.

No ADB device or configured Android virtual device was available. Live video texture filtering, GPU memory stability, actual frame timings, restart recovery, iOS behavior and a real-device demonstration remain unverified. The test build is for acceptance only.

### Upper page turn revision

The later phone recording showed the incoming photo remaining in a bowed strip at 5.03–5.35 seconds. The revised upper face now relaxes the bow as it opens. Its horizontal and vertical perspective share the same depth, with a moving shadow on the outgoing page. The lower curl and 48% handoff remain. The spring spreads more movement across the 350–450 ms release interval. The earlier benchmark above predates this revision.

Check a slow upward drag, a release just past halfway and a reverse drag. Watch the top edge of a photo and the text immediately below the hinge. The upper edge should straighten as it opens, with the revealed lower text stationary. Check the reverse direction and a cancelled turn as well.

## Device acceptance before rollout

### Resume regression

The recording showed the curved hinge around 3.84 seconds and a sliding transition around 11.45 seconds after returning to the same story. The recording does not identify the OS memory or frame timing event. The pager previously retained its temporary fallback indefinitely. On returning from hidden or paused to resumed, the pager now clears timing samples and temporary fallback state and reselects its supported renderer at rest. A memory warning during shader loading no longer discards a successful load. Reduced motion, unsupported renderers, low-RAM checks and new performance warnings still take precedence.

On a supported phone, start on story four, swipe partway and reverse, go Home, open the camera and return using the Vaaradhi icon. Check the same story and the curved transition on the first swipe. Repeat three times and compare with a cold launch. A brief notification overlay alone should not reset the performance budget.

### Full acceptance checklist

1. Compare the standard build and the test APK on the same phone. Verify an upper section stays stationary at first, the fold visibly bows, the next page opens and reverse travel retraces the motion. Check long Telugu text, portrait and wide images, the status bar and bottom controls.
2. Drag through 60%, hold for two seconds and return. Repeat with a video, a poll, a strip ad, a full-screen ad and a four-face creative. Check that the candidate did not start playback, receive a new impression or receive a duplicate exposure. Verify normal eligibility after a completed swipe using approved non-billable inventory.
3. Interrupt a fling, reverse twice and perform 50 quick swipes. Check for empty frames, seams, clipping, skipped or repeated stories, player restarts, ad clicks during movement, and stale controls. Check horizontal galleries, nested scrolling, sharing, voting, bookmarks, comments, and refresh at the first story.
4. Verify pagination under a slow connection, deep links, foreground return, force close and reopen, location changes, and accessibility with reduced motion. Verify cover fallback on low-RAM devices.
5. On low-, mid- and high-tier Android phones and a supported iPhone, record profile-mode build and raster timings, missed frames, memory before and after repeated loops, and video decoder behavior. Check both 60 Hz and higher refresh where available. Compare cold and warm runs. Capture an on-device demonstration. Review results before changing the default.

## Source inventory

- `lib/core/widgets/arc_flex.dart` and `shaders/arc_flex.frag` implement rendering, adaptive settling and fallback.
- `lib/core/widgets/flip_page_view.dart` integrates the optional surface and settled callback.
- `lib/spotlight/spotlight_screen.dart` opts Spotlight into the flag and deduplicates selections.
- `lib/widgets/ads/ad_viewability_detector.dart` and `lib/widgets/poll_card.dart` guard exposure.
- `android/app/src/main/kotlin/com/vaaradhi/vaaradhi/MainActivity.kt` provides the Android low-RAM signal.
- `pubspec.yaml` registers the shader.
- `test/arc_flex_test.dart`, `test/spotlight_strip_swipe_test.dart` and `test/spotlight_video_ad_flow_test.dart` cover geometry, physics, fallback, reversal, cancellation and playback.
- `docs/arc_flex_acceptance.md` records this review and the outstanding checks.
