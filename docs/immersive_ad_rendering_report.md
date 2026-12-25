# Immersive ad rendering correction

## Reference and root cause

The WhatsApp recording contains 356 frames at 480 × 1064 over 11.483 seconds. FFmpeg compared adjacent frames over the central artwork. It detected low-motion segments of about 1.45 seconds near the opening and 2.13 seconds between 3.45 and 5.58 seconds. The contact sheet shows the same Aasha Tech Coders art on the visible panels and repeated returns to a flat composition. The recording does not identify the APK build or show the backend payload, so it cannot establish whether the creative was a legacy image or an offer with repeated named assets.

The checkout already had an unbounded animation controller and a mathematical solid projection in `CubeAdSurface`. The immersive widget used a different transform, `anchoredFaceTransform`, which pinned both outer edges to the screen and moved their shared hinge. Its projected planes had no shared world-space rotation center. After horizontal release the widget also settled on a quarter turn. The source did not contain an automatic dwell timer in this renderer. The recording demonstrates dwell in the installed build, and the current source explains the viewport-pinned poster-flip appearance. [Cube source](../lib/widgets/ads/cube_ad_surface.dart)

The full-screen video player and its hosts already used expanding Stacks. The media gap in the source follows from containing decoded frames whose ratio differs from the viewport. Spotlight also preserves its fixed Android status-bar strip. The old full-width gradient, advertiser title and destination line covered the lower artwork without reserving layout height. The supplied recording shows a 3D creative, so source-encoded bars and the exact dimensions of the reported video cannot be established from it. [Video card](../lib/widgets/ads/video_ad_card.dart) · [Spotlight host](../lib/spotlight/spotlight_screen.dart)

## Implementation

`CubeAdSurface` now renders the immersive `W × H × W` body with the same view and perspective per face. Each centered local plane is translated by half a depth and rotated to its canonical orientation. Flutter's matrix operations compose the camera projection, view translation, shared yaw and local face transform in that order. The eye is 4.5 widths from the axis, giving a front-face test of `cos(yaw + faceYaw) > 1/9`. A uniform viewport fit uses the maximum projected extent about the fixed center. A cardinal portrait frame occupies the viewport and intermediate frames can expose the host background to keep the artwork inside the clip. The horizontal camera lies within the height of the solid, so the top and bottom are out of view.

The four prepared textures remain bound to their original exposure. Positive yaw displays FRONT, RIGHT, BACK, LEFT at consecutive quarter turns. The positive drag sign moves the projected front landmark right and a negative drag moves it left. The controller starts gently, then cruises at 30°/s for one revolution per 12 seconds. The first revolution takes approximately 12.24 seconds. A touch takes control at the painted angle. Release applies exponential friction toward the cruising speed, and cancellation resumes from the current angle. Visibility, route activity, backgrounding, reduced motion and disposal continue to gate motion.

Immersive video places the existing player in a full-size viewport and puts the disclosure, mute, and CTA on the media. The compact CTA uses the existing click handler and destination. Skip and countdown remain in the existing hosts. An aspect match fills the creative viewport. Other frames stay proportionate and complete over the existing edge treatment. A source with black pixels encoded into the frames needs a corrected source file to remove them.

The renderer uses the existing offer gate, creative decode and fallback, viewability detector, video controller, watch measurement and event handlers. It creates no delivery decision when a face changes or a revolution completes.

## Flutter rendering evidence

The fixture recording has 301 rendered frames over a 25-second simulated timeline at 12 samples per second. Its angle advanced throughout and reached 2.063325 revolutions. The before and after contact sheets sample the first 11.48 seconds at the same rate. The harness video uses labeled synthetic faces. It measures the Flutter rendering and angular timeline independently of an ad's allotted time. Raster measurements show that cardinal poses occupy all 393 × 852 pixels. The 45° pose retains the full width inside a 716-pixel-high bounding box and paints approximately 77.45% of the viewport.

- [Two-revolution Flutter recording](../build/reports/immersive-ad-correction/two-revolutions-flutter-harness.mp4)
- [Original contact sheet](../build/reports/immersive-ad-correction/reference-contact.jpg) and [corrected contact sheet](../build/reports/immersive-ad-correction/corrected-contact.jpg)
- [Rendered 45-degree pose](../build/reports/immersive-ad-correction/rotation/angles/45.png) and [angle-versus-time diagnostics](../build/reports/immersive-ad-correction/rotation/timeline.json)
- [Raster viewport measurements for all 11 poses](../build/reports/immersive-ad-correction/rotation/raster-bounds.json)

The video widget fixtures measured a 393 × 852 logical-pixel media viewport with zero reserved header or footer. These are the visible uncropped foreground bounds, rounded to two decimals. The test platform supplies decoded dimensions and controller events.

| Video fixture | Foreground | Per-edge gap |
| --- | --- | --- |
| Matching tall portrait | 393 × 852 | 0 |
| 9:16 portrait | 393 × 698.67 | 76.67 above and below |
| Square | 393 × 393 | 229.50 above and below |
| Landscape 16:9 | 393 × 221.06 | 315.47 above and below |

## Verification and remaining acceptance

Focused Dart analysis reported no issues. All 180 tests passed in the final consolidated regression run. They covered exact video geometry at four ratios, a single controller across viewport changes, playback lifecycle, left and right momentum, correct named assets, bound fallback, click deduplication and one v2 impression and qualifying 1,000 ms viewability event in both inline and immersive four-face fixtures. The suite also exercised refresh and offer recovery, request-generation protection, 20 navigation cycles with the same installation identity, delivery frequency and video watch accounting. [Consolidated test log](../build/reports/immersive-ad-correction/flutter-regressions.log) · [Video measurements](../build/reports/immersive-ad-correction/video-geometry.json)

ADB found zero connected devices. The installed emulator has no configured virtual device and reports missing hardware acceleration. Android screenshot and recording acceptance, native decoding and frame pacing, and live delivery after refresh and restart remain pending. The authorized isolated backend and the source video that exhibited the reported gaps were also unavailable. Flutter raster evidence measures the renderer independently of native Android playback.

## Signed Android release

The isolated release build produced a universal APK for `com.varadhi` version `1.8.6+31`. Build 31 follows the previous release at version code 30. The APK is 72,073,939 bytes and contains `armeabi-v7a`, `arm64-v8a`, and `x86_64`. Android tools verified APK Signature Scheme v2 and a signing certificate that matches the previous release. The manifest has debugging and test-only mode disabled.

The build retained the existing four-face production origin, kept Capability V1 disabled, and used the regular release configuration. The production checkout's APK output directory was preserved. The initial SDK ownership error was resolved with a Git trust setting scoped to the build process and SDK path.

APK SHA-256 `d7544cddc3e9afa60e6b68a0257ad265f46fc9c44b5a39d635ea70940fc2163f`.

[Signed APK](../build/reports/immersive-ad-correction/vaaradhi-immersive-1.8.6-31.apk) · [APK verification](../build/reports/immersive-ad-correction/apk-verification.txt) · [Build log](../build/reports/immersive-ad-correction/android-build-retry.log)

## Modified files

- `lib/widgets/ads/cube_ad_surface.dart`
- `lib/widgets/ads/video_ad_card.dart`
- `lib/screens/splash_screen.dart`
- `test/ad_aspect_video_test.dart`
- `test/ad_continuous_cube_test.dart`
- `test/ad_engine_v5_test.dart`
- `test/ad_engine_v6_test.dart`
- `test/ad_four_face_render_test.dart`
- `test/ad_viewport_rotation_test.dart`
- `test/video_ad_full_screen_test.dart`
- `docs/immersive_ad_rendering_report.md`

## Rollback

Revert this presentation patch and its tests. For devices that already have the corrected release, build the previous presentation with the same application ID and signing key and a version code above the installed build. Install through the existing release process so local drafts, account state and installation identity are preserved.
