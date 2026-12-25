# CMR reference and VAARADHI immersive projection

## Reference evidence and root cause

Both screen recordings are 384 × 850 pixels. FFmpeg decoded 392 CMR frames over 9.751 video seconds and 622 VAARADHI frames over 10.382 video seconds into frame sheets. CMR shows a largely screen-filling flat pose at 2.0 s and connected faces crossing the screen at 8.69 s. Its projected face edges can extend outside the viewport. The supplied VAARADHI capture has two faces at 1.07 s and a nearly flat face at 2.52 s. The wider dark bands follow the projected face outline. One face elsewhere in the turn also shows a larger contain margin within its plane.

The paired diagonal frames have seams at approximately 51% and 55% of screen width, respectively. On a common 384 × 794 crop below the status bar and above the navigation area, traces of the visible outlines cover approximately 96.7% for CMR and 83.2% for the recorded VAARADHI frame. These are estimates from visible boundaries. The clips do not expose their exact yaw angles or camera settings. [Original CMR recording](../build/reports/cmr-immersive-projection/cmr-reference-original.mp4) · [Original VAARADHI recording](../build/reports/cmr-immersive-projection/vaaradhi-before-original.mp4) · [Near-diagonal comparison](../build/reports/cmr-immersive-projection/diagonal-comparison.png) · [Reference outlines](../build/reports/cmr-immersive-projection/reference-poses.json)

The Spotlight slot and Splash body already gave the immersive renderer their full parent constraints. The layout measured the available width and height, centered the face transforms in a Stack and clipped at the host viewport. Disclosure, dismissal and tap actions used overlays. The shortage came from uniformly shrinking the entire projected solid to fit the most extreme vertex, then containing each decoded image inside its plane. Different image ratios changed the painted texture rectangle. The physical faces already shared a single height.

## Projection and texture fitting

Both versions use a connected `W × H × W` cuboid with `W × H` vertical planes, a common Y-axis and the same named-face mappings. The old camera moved from 4.5 to 2.414 viewport widths from the axis and used a conservative fit scale, about 0.888 at 45°. The new four-face immersive path keeps the eye at 2.5 widths and the scale at 1 throughout the turn. The original plane-to-world transforms, angle, and gesture timing drive all four faces. The frame clips the projected material at the viewer's edges.

For each visible face, the renderer intersects its horizontal plane interval with the left and right clip half-spaces before perspective division. The smaller projected depth denominator sets a conservative height for that interval. Each source is uniformly contained in that safe rectangle and moved only as far horizontally as needed. The original image bounds stay inside the viewport. Two sampled colors from decoded picture edges form the remaining face material as a simple gradient. Only the original texture reports creative paint. The sampler runs once per loaded immersive exposure, outside the animation loop. [Renderer](../lib/widgets/ads/cube_ad_surface.dart) · [Four-face loader and mapping](../lib/widgets/ads/four_face_ad_surface.dart)

| Angle | Build 32 face silhouette | Build 33 clipped face silhouette | Build 33 matched artwork |
| --- | --- | --- | --- |
| 0° | 100.0% | 100.0% | 100.0% |
| 15° | 77.5% | 91.0% | 84.4% |
| 30° | 75.1% | 95.4% | 83.2% |
| 45° | 84.6% | 95.2% | 82.5% |

These are projected areas for a 384 × 794 viewport. The matte figure and artwork figure differ because the near seam and sides can occupy the screen while original logos and copy stay inside the clip. Wider or shorter originals may leave more visible material. A creative designed for the usable viewport ratio fills the cardinal pose. For example, 1080 × 2340 matches a 9:19.5 viewport. [All 13 requested angles with bounds and mixed-ratio coverage](../build/reports/cmr-immersive-projection/cmr-angular-coverage.json)

## Creative provenance

The locally matching Aasha Tech Coders source files are `ATC_3D_Ad_1080x2340.png`, `ATC_Poster_Ad_1080x2340.png`, and `ATC_Interstitial_Ad_1080x2340.png`. Each is 1080 × 2340. The original orange VAARADHI artwork was unavailable in the project media and local creative records I checked. Its decoded dimensions and uploaded face order remain unknown. The offline comparison uses the three local matches and an explicitly labeled synthetic 1080 × 2340 fourth image. The fixture order is for the harness. The production loader still resolves the issued `front`, `right`, `back`, and `left` values without modifying production assets. Separate projection tests cover mixed 1080 × 2340, 720 × 1280 and 1080 × 1920 sources.

## Evidence and remaining acceptance

Focused Dart analysis found no issues. All 211 tests passed, including the new 45° raster golden, locked camera and shared-edge math, mixed-ratio artwork bounds, two turns of continuous rotation, gesture direction, pause and resume, and four decoded textures. The fixture uses one exposure and preserves the measured v2 impression, 50%/1000 ms viewability, click sequence, and deduplication. The regression run exercised offer expiry, frequency and recovery fixtures for Home, Search and Inside Article and included the current Video, Poster, Box, Local Listing and Bottom Sticky renderers. [Regression log](../build/reports/cmr-immersive-projection/flutter-final.log)

- [Corrected Flutter capture over two full revolutions](../build/reports/cmr-immersive-projection/corrected-two-revolutions.mp4)
- [Before and after Flutter captures](../build/reports/cmr-immersive-projection/before-after-two-revolutions.mp4)
- [Thirteen Flutter poses with local creative fixtures](../build/reports/cmr-immersive-projection/matched-artwork)
- [45° labeled fixture golden](../test/goldens/cmr-immersive-45.png)

ADB reported zero attached devices and the emulator listed zero AVDs. The after-correction recordings are Flutter harness raster output. Native Android rendering, device frame timings and the live refresh and app-reopening checks remain for physical-phone acceptance. The test harness uses synthetic non-billable fixtures and fixture API responses.

## Signed Android release

Build `1.8.6+33` is a non-debuggable, non-test APK for `com.varadhi`. Android tools verified APK Signature Scheme v2 and the same release certificate used for build 32. It includes `arm64-v8a`, `armeabi-v7a` and `x86_64` and is 72,155,859 bytes. The build preserved the authorized four-face production origin and left Capability V1 and acceptance mode disabled. The earlier release and both staged APK copies were preserved and their hashes verified.

APK SHA-256 `51f1f96168fa8898c722051ebad703fb8e0364847b63aae0dd290ad6f95d1687`.

[Signed APK](../build/reports/cmr-immersive-projection/vaaradhi-cmr-immersive-1.8.6-33.apk) · [APK verification](../build/reports/cmr-immersive-projection/apk-verification.txt) · [Build log](../build/reports/cmr-immersive-projection/android-build.log)

## Modified files

- `lib/widgets/ads/cube_ad_surface.dart`
- `lib/widgets/ads/four_face_ad_surface.dart`
- `test/ad_viewport_rotation_test.dart`
- `test/goldens/cmr-immersive-45.png`
- `docs/cmr_immersive_projection_report.md`

## Rollback

Reverse this presentation patch and its tests. For an in-place downgrade of presentation on a device with the newer release, build the preceding presentation using the existing application ID and signer with a version code above the installed build. Keep the installation and its data in place.
