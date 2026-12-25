# VAARADHI immersive 3D rendering

## Root cause and renderer change

The immersive four-image route already used the fixed, close camera from build 33. The immersive single-image route still selected the older adaptive framing because the fixed camera required an explicit list of four textures. At a diagonal, that adaptive framing reduced the size of the entire cuboid. The single-image route also used the viewport dimensions as a proxy for the source aspect ratio and filled margins with enlarged copies of the creative.

Both immersive modes now use the same fixed camera and the full finite creative viewport. Each connected face measures viewport width × viewport height, with a square horizontal cross-section and a camera 2.5 viewport widths from the vertical axis. Camera scale stays at 1 throughout the turn. Orientation, culling and projection use the same perspective, so neighboring faces meet on their shared vertical edge. The non-immersive host continues to use its compact geometry.

The creative specification is **1080 × 2340 px (9:19.5)** for single-image ads, all four named faces and fallback artwork. Each decoded texture is uniformly contained inside its projected safe area. Legacy textures use their actual dimensions and remain eligible. Shading sampled from each image's edges fills the parts of the face outside the safe area. One decoded image is shared across the single-image ad's four surfaces. The viewport may clip the surrounding face material as it rotates, with the complete artwork fitting inside the visible frame.

The host's Sponsored, Skip, close and CTA controls retain their existing stationary overlays and behavior. The renderer uses the existing rotation controller, gestures, preload, backend face mapping, fallback and exposure tracking. No backend, inventory, creative asset or rollout configuration was edited for this change.

## Reference recordings and coverage

The reviewed phone recordings are the 2:25:10 PM single-image clip, the 2:25:44 PM four-image clip and the 12:47:44 PM (1) CMR clip. At 0.416 s, the single-image clip shows both faces with a centered seam and open corners. At 1.25 s, the orange creative shows roughly 70 px of upper and 50 px of lower margin near center, even while almost face-on. At 2.49 s, its visible artwork is shorter than the adjacent Aasha face. The CMR frame at 8.69 s shows a near-diagonal seam with the face material reaching the top and bottom of the viewport. The recordings include Android system bars. The estimates below use a 384 × 794 px crop starting at y=39.

| Measure | Coverage |
| --- | ---: |
| Old single-image camera, projected face area at 45° | 84.6% |
| Shared camera, projected face area at 45° | 95.2% |
| Shared camera, 9:19.5 artwork area at 45° in a matching viewport | 82.5% |
| Shared camera, 9:19.5 artwork area face-on in a matching viewport | 100% |
| CMR, manually traced near-diagonal silhouette | 96.7% |
| Old single-image recording, manually traced near-diagonal artwork at 0.416 s | 85.6% |
| Old four-image recording, manually traced orange artwork near face-on at 1.25 s | 83.1% |
| Old four-image recording, manually traced combined artwork at 2.49 s | 76.9% |

Projected face coverage counts the surface material. Artwork coverage counts the contained texture area. At 45° the shared camera's silhouette reaches both viewport edges vertically. The corners outside the silhouette account for about 2.4% of the full viewport in each half. The 98–100% face-on target applies when artwork and viewport proportions match closely. For example, the matched portrait fills the height and covers approximately 95.4% of the wider 384 × 794 recorded viewport face-on.

Three originals matching Aasha Tech Coders faces were verified at 1080 × 2340 px. They are `ATC_3D_Ad_1080x2340.png`, `ATC_Poster_Ad_1080x2340.png` and `ATC_Interstitial_Ad_1080x2340.png`. The original orange creative's pixel dimensions are unknown. The isolated matched four-face fixture includes a labeled synthetic fourth image. The mixed-size fixtures use 1080 × 2340, 1080 × 1920, 852 × 1846 and 1080 × 1080 px. Their order is test-only. Production retains the backend's front, right, back and left mapping.

## Verification evidence

The report folder contains the two supplied VAARADHI clips, extracted reference poses, manual pose traces, comparison images, a Flutter rotation recording and per-angle PNGs with coverage data. The matching single-image capture uses the Aasha original from the recording. Standard single-image, standard four-image and legacy four-image Flutter captures cover 0°, 15°, 30°, 45°, 60°, 75°, 90°, 135°, 180°, 225°, 270°, 315° and 360°. The regression suite includes the golden test, different viewport ratios, connected-edge projection, fixed scale, gestures, two rotations, exposure accounting, frequency, fallback, refresh and restart recovery.

Flutter analysis reported no issues in the four changed Dart files. The final advertisement regression run passed all 216 tests, including the matched local artwork and a decode failure while the viewport is idle.

The Android SDK reported zero connected devices and zero installed AVDs. Android acceptance requires a phone check of visual continuity and frame pacing, left and right swipe response, pause and resume, the system bars and overlay actions, and one exposure for the four named faces. Run these checks with authorized inventory. Orange-creative acceptance requires the original production asset in an authorized test session.

## Files modified

- `lib/widgets/ads/cube_ad_surface.dart` shares the immersive geometry and manages the single-image provider and texture lifecycle.
- `lib/widgets/ads/four_face_ad_surface.dart` shares texture painting and material sampling while retaining decoded-face ownership.
- `lib/widgets/ads/cube_ad_artwork.dart` contains the shared proportion-preserving texture and edge material painter.
- `test/ad_unified_cube_test.dart` covers the three rendering scenarios, optional matched artwork and asynchronous decode failure.

## Signed release

The signed `com.varadhi` APK is version 1.8.6, build 34. It is available at `build/reports/unified-immersive-cube/vaaradhi-unified-immersive-1.8.6-34.apk`.

SHA-256 `cd29e31f3f282eacfc43884f5df45e24466dbbdad8969ef7c484abecec42014b`

APK Signature Scheme v2 verification passed with the same release certificate as build 33. The APK contains ARM64, ARMv7 and x86-64 binaries. All three retained copies of build 33 matched the prior SHA-256.
