# VAARADHI immersive viewport and single-surface video

## Android reference recordings

- **3D, 8.49.35 AM**. The 480 × 1064 video stream contains 459 decoded frames over 7.664 seconds. At 2.4 s a near-cardinal face nearly fills the usable screen. Around 4.0 s, two connected faces remain in motion and the dark area is most noticeable away from their shared edge. The faces show different artwork.
- **Video, 8.50.53 AM**. The 480 × 1064 video stream contains 268 decoded frames over 8.324 seconds. At 1.6, 3.2 and 7.2 s the main portrait video ends just below the red promotional banner. The same banner is visible again in the darker band below it. The upper band likewise changes with the underlying shot. At 1.6 s the strong horizontal transitions at rows 130 and 984 bound an approximately 480 × 854 foreground, consistent with 9:16. That is a measurement of the screen recording. The original creative file is needed to establish its exact decoded dimensions and inspect any source-encoded edges.

Both streams were decoded into frame contact sheets. The visual review compared the sampled poses and the recurring second promotional banner against the actual Flutter widget trees.

## 3D viewport and camera

Spotlight uses a full-size positioned canvas inside its existing pager. Splash uses its Scaffold body. The immersive widget takes both dimensions from its parent, uses a matching AspectRatio, centers the face transforms in a Stack and clips at the viewport. System insets apply to overlay controls. The canvas has zero separate ad header and footer reservations. The visible gap came from the former camera at 4.5 cuboid widths from the axis and the uniform fit that reduced height whenever projected width reached the side edges. Simply increasing the fixed scale would clip front-facing artwork.

The cuboid remains `W × H × W`. The camera stays at 4.5 widths near a cardinal face and approaches `1 + √2` widths at a diagonal. That diagonal distance balances the normalized width and height constraints for the square cross-section. A smooth angular blend controls camera distance, and a conservative smooth maximum rounds the crossover of the projected bounds. The fit stays centered on the same world axis. Projection and culling use the same camera. The camera change computes the fit from two opposite-corner pairs once per rendered frame. [Projection source](../lib/widgets/ads/cube_ad_surface.dart)

With inverse focal length `p` normalized by viewport width, a point at depth `z` divides by `1 + p(1/2 − z/W)`. At a diagonal the horizontal extent is `√2 / (1 + p/2)` and the vertical extent is `1 / (1 − p(√2 − 1)/2)`. Setting the two equal gives `p = 1 / (√2 + 1/2)`. The projected bounds are scaled uniformly with a small safety margin near the crossover.

Continuous rotation, angle, speed, direction, gestures, preload, fallback and face ordering use the same implementation. Compatible artwork still fills the cardinal viewport. At intermediate angles some background remains outside the true silhouette. Contain fitting also preserves any on-face gaps required by an artwork's own proportions.

The projected tests cover widths from 320 to 480 logical pixels at 9:16, 9:18, 9:19.5, 9:20 and 9:21. The table uses a 393 × 851.5 viewport. Edge gaps measure the nearest point of the silhouette. Coverage measures the whole polygon, including the effect of the sloped edges.

| Angle | Polygon coverage before → after | Top/bottom gap each before → after | Uniform scale before → after |
| --- | --- | --- | --- |
| 0°, 90°, 180°, 270°, 360° | 100% → 100% | 0 → 0 | 1.000 → 1.000 |
| 30°, 60° | 74.07% → 75.14% | 73.25 → 49.32 | 0.790 → 0.822 |
| 45°, 135°, 225°, 315° | 77.30% → 84.60% | 68.57 → 1.89 | 0.795 → 0.888 |

[Before-and-after bounds, camera distance and coverage](../build/reports/final-immersive-viewport/angular-coverage.json)

## Video viewport

The previous mismatch branch mounted an additional `VideoPlayer(raw)` in a `BoxFit.cover` backdrop and darkened it. The measured foreground simultaneously rendered the same controller in `BoxFit.contain`. The second texture view caused the repeated banners in the bands. There was one playback controller.

The immersive host now gives its single measured player the entire media viewport. A ratio match fills it. Other sources use a centered, proportionate fit over the viewport's solid black paint. The poster fallback also uses one contained image. A layout change updates the fit on the same player and texture widget. The Sponsored, Skip, Close, Mute and CTA overlays retain their existing ownership and timing. [Video card](../lib/widgets/ads/video_ad_card.dart) · [Poster renderer](../lib/widgets/ads/full_screen_ad_image.dart)

At 393 × 852 logical pixels, a matching portrait fixture fills 393 × 852. A 9:16 fixture displays 393 × 698.67, leaving 76.67 pixels above and below. A square displays 393 × 393, and a 16:9 landscape video displays 393 × 221.06. To fill this example viewport while preserving the entire composition, author a portrait creative at the viewport ratio of approximately 9:19.5, for example 1080 × 2340. Keep essential copy within the creator's intended safe area for nearby phone ratios.

## Verification and evidence

Focused Dart analysis reported no issues. All 182 ad regression tests passed. The viewport tests checked every degree over a complete turn at five portrait ratios and checked labeled faces, shared edges, gesture direction and playback continuity. The player fixtures counted one mounted texture and one platform player and observed the same texture state across five portrait ratios before verifying disposal. Existing suites covered watch-time qualification, impression and click deduplication, offer expiry, frequency, and fixture recovery on Home, Search and Inside Article. [Regression log](../build/reports/final-immersive-viewport/flutter-regressions.log) · [Video fixture measurements](../build/reports/final-immersive-viewport/video-geometry.json)

- [Android reference at 4.0 s](../build/reports/final-immersive-viewport/reference-3d.png)
- [Android video reference at 1.6 s](../build/reports/final-immersive-viewport/reference-video.png)
- [45° renderer comparison, before on the left](../build/reports/final-immersive-viewport/before-after-45.png)
- [Two-revolution Flutter renderer comparison, before on the left](../build/reports/final-immersive-viewport/before-after-rotation.mp4)
- [Corrected Flutter angle timeline](../build/reports/final-immersive-viewport/rotation/timeline.json)

The paired renderer capture contains 301 frames at 12 samples per second. The corrected timeline reached 2.063325 revolutions over 25 simulated seconds.

ADB found zero connected devices and the installed emulator has no configured virtual device or hardware acceleration. The comparison shows actual Flutter harness output. Android playback of the original creative, native frame timings and memory, after-change phone recordings, and live refresh and restart checks require a device or working emulator and the authorized isolated inventory. The ad-disappearance incident remains open pending that independent native check.

## Signed Android release

The release is `com.varadhi` version `1.8.6+32`, with the same signing certificate as build 31. APK Signature Scheme v2 verified successfully. The manifest has debugging and test-only mode disabled. The 72,073,939-byte APK includes `armeabi-v7a`, `arm64-v8a`, and `x86_64`.

The isolated build used the existing production four-face setting and origin, with Capability V1 and acceptance mode disabled. Earlier release artifacts were preserved. The first build run stopped after generating all three AOT outputs. The resumed run reused the cached compilation and completed packaging.

APK SHA-256 `4a44454353af52c3a6232f7413f9a27ee5a5d21cfda26c7dae250f25e8be111a`.

[Signed APK](../build/reports/final-immersive-viewport/vaaradhi-final-immersive-1.8.6-32.apk) · [Signature and manifest verification](../build/reports/final-immersive-viewport/apk-verification.txt) · [Completed build log](../build/reports/final-immersive-viewport/android-build-resume.log)

## Modified files

- `lib/widgets/ads/cube_ad_surface.dart`
- `lib/widgets/ads/full_screen_ad_image.dart`
- `lib/widgets/ads/video_ad_card.dart`
- `test/ad_aspect_video_test.dart`
- `test/ad_continuous_cube_test.dart`
- `test/ad_viewport_rotation_test.dart`
- `docs/final_immersive_viewport_report.md`

## Rollback

Revert this presentation patch and its tests. For a device already running the corrected build, package the previous presentation with the same application ID and signing certificate and a version code above the installed build. Keep the installation and its data in place.
